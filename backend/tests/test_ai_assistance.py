"""Evidence-linked, advisory AI assistance (RM-081).

The gateway runs a scripted local provider, so every reply is deterministic. Documents
pass through the real RM-031/RM-032 pipeline and RM-050 search projection.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, body, csrf
from conftest import AppFactory
from research_support import Actor, department_of, grant
from sqlalchemy import Engine, text
from submission_support import submit
from test_authorized_search import project_search, submitted_version
from test_metadata_validation import (
    candidates,
    pdf_text,
    processed_version,
    started_work,
    submitted_work,
)

from app.documents_submissions.storage import SubmissionFileStore
from app.integrations.public import (
    AIGateway,
    AIProviderError,
    GatewayConfiguration,
    ProviderCall,
    ProviderReply,
)
from app.research_knowledge.assistance_jobs import assistance_job_handlers
from app.system.work import run_next_job

pytestmark = pytest.mark.postgres

Reply = Callable[[ProviderCall], object]


@dataclass
class ScriptedProvider:
    reply: Reply
    name: str = "fake-local"
    locality: str = "local"
    adapter_version: str = "fake-v1"
    model: str = "fake-model"
    model_revision: str = "rev-1"
    calls: list[ProviderCall] = field(default_factory=list[ProviderCall])

    def complete(self, call: ProviderCall, timeout_seconds: float) -> ProviderReply:
        self.calls.append(call)
        reply = self.reply(call)
        if isinstance(reply, BaseException):
            raise reply
        content = reply if isinstance(reply, str) else json.dumps(reply)
        return ProviderReply(content=content, model=self.model, model_revision=self.model_revision)


def gateway(provider: ScriptedProvider) -> AIGateway:
    return AIGateway(
        provider,  # type: ignore[arg-type]
        GatewayConfiguration(max_attempts=1, retry_backoff_seconds=0),
    )


def first_reference(call: ProviderCall, prefix: str = "passage:") -> str:
    return next(item.reference for item in call.inputs if item.reference.startswith(prefix))


def summary_reply(call: ProviderCall) -> object:
    return {
        "summary": "The report schedules heating from building occupancy.",
        "source_references": [first_reference(call)],
    }


def replying(value: object) -> Reply:
    """A provider reply that ignores the call: a payload, text, or an error to raise."""

    def reply(call: ProviderCall) -> object:
        return value

    return reply


def request(
    actor: Actor, version_id: str, task: str, *, key: str | None = None, **extra: Any
) -> Any:
    return actor.client.post(
        f"{API}/submission-versions/{version_id}/ai-assistance",
        json={"task": task, **extra},
        headers=csrf(actor.me) | {"Idempotency-Key": key or uuid4().hex},
    )


def run_jobs(database: Engine, ai: AIGateway) -> int:
    ran = 0
    handlers = assistance_job_handlers(ai)
    while run_next_job(database, handlers, worker_id="rm081", lease_seconds=60) is not None:
        ran += 1
    return ran


def reports(actor: Actor, version_id: str) -> dict[str, Any]:
    response = actor.client.get(f"{API}/submission-versions/{version_id}/ai-assistance")
    assert response.status_code == 200, response.text
    return body(response)


def count(database: Engine, table: str) -> int:
    with database.connect() as connection:
        return connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()


# Disabled and failing providers keep the manual workflow


def test_disabled_assistance_is_stated_and_leaves_manual_validation_working(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, _, _, version_id = submitted_work(app_factory, database, submission_store)
    owner = Actor(app_factory(), "researcher")

    status = owner.client.get(f"{API}/ai-assistance/status")
    refused = request(owner, version_id, "SUMMARY")
    listed = reports(owner, version_id)

    assert body(status) == {"state": "disabled", "provider": None, "model": None}
    assert refused.status_code == 409
    assert body(refused)["error"]["code"] == "ai_assistance_disabled"
    assert listed == {"items": [], "state": "disabled"}
    assert count(database, "ai_assistance_reports") == 0
    # RM-033 validation does not depend on assistance.
    title = candidates(owner, work_id)[(1, "TITLE")]
    accepted = owner.client.post(
        f"{API}/metadata-candidates/{title['id']}/decisions",
        json={"decision": "ACCEPT"},
        headers=csrf(owner.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert accepted.status_code == 201, accepted.text


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (replying(AIProviderError("timeout")), "timeout"),
        (replying(AIProviderError("unavailable")), "provider_unavailable"),
        (replying("Not JSON at all."), "invalid_output"),
        (
            replying({"summary": "Made up.", "source_references": ["passage:9999"]}),
            "invalid_output",
        ),
    ],
    ids=["timeout", "provider-down", "not-json", "invented-reference"],
)
def test_failed_assistance_is_a_typed_state_with_its_call_provenance(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
    reply: Reply,
    reason: str,
) -> None:
    _, _, _, version_id = submitted_work(app_factory, database, submission_store)
    ai = gateway(ScriptedProvider(reply))
    owner = Actor(app_factory(ai_gateway=ai), "researcher")
    assert request(owner, version_id, "SUMMARY").status_code == 202

    assert run_jobs(database, ai) == 1
    [report] = reports(owner, version_id)["items"]

    assert report["status"] == "UNAVAILABLE"
    assert report["unavailable_reason"] == reason
    assert report["claims"] == []
    assert report["provenance"]["provider"] == "fake-local"
    assert report["provenance"]["prompt_template_id"] == "summarize_document"
    # A failure is never presented as an empty result.
    assert "Not JSON" not in json.dumps(report)


# Authorization and evidence


def test_only_readers_of_the_exact_version_request_and_see_cited_assistance(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    _, _, _, version_id = submitted_work(app_factory, database, submission_store)
    provider = ScriptedProvider(summary_reply)
    ai = gateway(provider)
    owner = Actor(app_factory(ai_gateway=ai), "researcher")
    outsider = Actor(app_factory(ai_gateway=ai), "mathematician")

    key = uuid4().hex
    created = request(owner, version_id, "SUMMARY", key=key)
    retried = request(owner, version_id, "SUMMARY", key=key)
    hidden_request = request(outsider, version_id, "SUMMARY")
    hidden_list = outsider.client.get(f"{API}/submission-versions/{version_id}/ai-assistance")

    assert created.status_code == 202, created.text
    assert retried.status_code == 200 and body(retried)["id"] == body(created)["id"]
    assert body(created)["status"] == "QUEUED"
    assert (hidden_request.status_code, hidden_list.status_code) == (404, 404)
    assert run_jobs(database, ai) == 1

    [report] = reports(owner, version_id)["items"]
    assert report["status"] == "COMPLETE"
    assert report["task"] == "SUMMARY"
    assert report["version_number"] == 1
    assert report["requested_by"]["display_name"] == "Rui Researcher"
    [claim] = report["claims"]
    assert claim["kind"] == "SUMMARY"
    assert claim["text"] == "The report schedules heating from building occupancy."
    assert claim["support"] == "SUPPORTED"
    [evidence] = claim["evidence"]
    assert evidence["version_number"] == 1
    assert evidence["page_number"] == 1
    assert evidence["start_offset"] == 0 and evidence["end_offset"] > 0
    assert "Occupancy-aware heating schedules" in evidence["excerpt"]
    assert report["provenance"] == {
        "provider": "fake-local",
        "provider_locality": "local",
        "model": "fake-model",
        "model_revision": "rev-1",
        "prompt_template_id": "summarize_document",
        "prompt_template_version": 1,
        "policy_version": "v1-implementation-policies-2026-09-21",
        "output_schema": "SummarizeDocumentOutput",
        "output_schema_version": 1,
        "attempts": 1,
    }
    assert report["passages"] == {"used": 1, "total": 1}
    assert report["stale"] is False
    assert any("advisory" in item.lower() for item in report["limitations"])
    # The provider received only this version's passages, by reference.
    assert [item.reference for item in provider.calls[0].inputs] == ["passage:0"]

    # Derived assistance is as visible as its source: the department coordinator, who
    # may read the submitted version, sees it too; the outsider still cannot.
    coordinator = Actor(app_factory(ai_gateway=ai), "coordinator").act_as("department_coordinator")
    assert [item["id"] for item in reports(coordinator, version_id)["items"]] == [report["id"]]
    with database.connect() as connection:
        audited = connection.execute(
            text(
                "SELECT count(*) FROM audit_records "
                "WHERE action = 'ai_assistance.requested' AND resource_id = :id"
            ),
            {"id": report["id"]},
        ).scalar_one()
    assert audited == 1


def test_metadata_suggestions_are_grounded_or_marked_unsupported_and_never_authoritative(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, _, _, version_id = submitted_work(app_factory, database, submission_store)

    def metadata_reply(call: ProviderCall) -> object:
        reference = first_reference(call)
        return {
            "candidates": [
                {
                    "field": "title",
                    "outcome": "found",
                    "value": "Occupancy-aware heating schedules",
                    "confidence": "explicit",
                    "source_references": [reference],
                },
                {
                    # Paraphrased: not in the cited passage, so it is unsupported.
                    "field": "abstract",
                    "outcome": "found",
                    "value": "Buildings on campus consume most energy.",
                    "confidence": "inferred",
                    "source_references": [reference],
                },
                {
                    "field": "keywords",
                    "outcome": "found",
                    "value": "energy demand; sensor networks",
                    "confidence": "explicit",
                    "source_references": [reference],
                },
            ]
        }

    ai = gateway(ScriptedProvider(metadata_reply))
    owner = Actor(app_factory(ai_gateway=ai), "researcher")
    assert request(owner, version_id, "METADATA").status_code == 202
    validated_before = count(database, "validated_submission_metadata")
    run_jobs(database, ai)

    [report] = reports(owner, version_id)["items"]
    title, abstract, keywords = report["claims"]
    assert (title["field"], title["support"]) == ("TITLE", "SUPPORTED")
    [span] = title["evidence"]
    assert span["excerpt"] == "Occupancy-aware heating schedules"
    assert (span["start_offset"], span["end_offset"]) == (0, len(span["excerpt"]))
    assert (abstract["field"], abstract["support"]) == ("ABSTRACT", "UNSUPPORTED")
    assert abstract["unsupported_reason"] == "VALUE_NOT_IN_CITED_PASSAGE"
    assert abstract["evidence"] == []
    assert (keywords["field"], keywords["support"]) == ("KEYWORDS", "SUPPORTED")
    assert keywords["keywords"] == ["energy demand", "sensor networks"]

    # The report changed nothing authoritative.
    assert count(database, "validated_submission_metadata") == validated_before
    assert candidates(owner, work_id)[(1, "TITLE")]["status"] == "PENDING"

    # A person applies the suggestion only through the RM-033 decision path.
    candidate = candidates(owner, work_id)[(1, "TITLE")]
    corrected = owner.client.post(
        f"{API}/metadata-candidates/{candidate['id']}/decisions",
        json={
            "decision": "CORRECT",
            "corrected_value": title["text"],
            "rationale": f"Corrected using AI assistance report {report['id']}.",
        },
        headers=csrf(owner.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert corrected.status_code == 201, corrected.text
    assert body(corrected)["validated"]["value"] == "Occupancy-aware heating schedules"
    assert body(corrected)["decision"]["decided_by"]["display_name"] == "Rui Researcher"


def test_research_areas_are_matched_to_the_taxonomy_and_never_written(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    _, _, _, version_id = submitted_work(app_factory, database, submission_store)
    area_id = uuid4()
    with database.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO research_areas (id, code, name, active, created_at) "
                "VALUES (:id, 'BUILDING-ENERGY', 'Building energy', true, now())"
            ),
            {"id": area_id},
        )

    def areas_reply(call: ProviderCall) -> object:
        # The active taxonomy is supplied as a separate, non-document input.
        taxonomy = next(item for item in call.inputs if item.reference == "taxonomy:research_areas")
        assert "Building energy" in taxonomy.text
        return {
            "candidates": [
                {
                    "label": "building energy",
                    "confidence": "inferred",
                    "source_references": [first_reference(call)],
                },
                {
                    "label": "Quantum gravity",
                    "confidence": "uncertain",
                    "source_references": [first_reference(call)],
                },
                {
                    "label": "Building energy",
                    "confidence": "inferred",
                    "source_references": ["taxonomy:research_areas"],
                },
            ]
        }

    ai = gateway(ScriptedProvider(areas_reply))
    owner = Actor(app_factory(ai_gateway=ai), "researcher")
    assert request(owner, version_id, "RESEARCH_AREAS").status_code == 202
    run_jobs(database, ai)

    [report] = reports(owner, version_id)["items"]
    matched, unknown, uncited = report["claims"]
    assert matched["research_area"] == {"id": str(area_id), "name": "Building energy"}
    assert matched["support"] == "SUPPORTED"
    assert unknown["research_area"] is None
    assert unknown["unsupported_reason"] is None
    # Citing only the taxonomy is no document evidence.
    assert uncited["support"] == "UNSUPPORTED"
    assert uncited["unsupported_reason"] == "NO_DOCUMENT_EVIDENCE"
    assert count(database, "research_work_areas") == 0


# Version changes and staleness


def test_version_changes_compare_only_changed_passages_of_the_same_submission(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    # Unsubmitted drafts: a submitted deliverable no longer accepts new versions.
    _, _, draft = started_work(app_factory, database)

    def changes_reply(call: ProviderCall) -> object:
        return {
            "summary": "Version 2 adds a results section.",
            "source_references": [first_reference(call), first_reference(call, "earlier:")],
        }

    provider = ScriptedProvider(changes_reply)
    ai = gateway(provider)
    owner = Actor(app_factory(ai_gateway=ai), "researcher")
    first = processed_version(owner, database, submission_store, draft)
    second = processed_version(
        owner,
        database,
        submission_store,
        draft,
        pdf_text("Occupancy-aware heating schedules\nResults\nHeating hours fell by a fifth."),
    )
    same = processed_version(
        owner,
        database,
        submission_store,
        draft,
        pdf_text("Occupancy-aware heating schedules\nResults\nHeating hours fell by a fifth."),
    )
    *_, other_version = submitted_work(app_factory, database, submission_store)

    for target, compared, status in (
        (first, second, 422),  # not earlier
        (second, other_version, 422),  # another submission
        (second, str(uuid4()), 404),
    ):
        refused = request(owner, target, "VERSION_CHANGES", compared_version_id=compared)
        assert refused.status_code == status, refused.text
    assert request(owner, second, "VERSION_CHANGES").status_code == 422

    assert request(owner, second, "VERSION_CHANGES", compared_version_id=first).status_code == 202
    assert request(owner, same, "VERSION_CHANGES", compared_version_id=second).status_code == 202
    run_jobs(database, ai)

    [changed] = reports(owner, second)["items"]
    assert changed["status"] == "COMPLETE"
    assert changed["compared_version_number"] == 1
    [claim] = changed["claims"]
    assert {item["version_number"] for item in claim["evidence"]} == {1, 2}
    assert len(provider.calls) == 1
    # Identical processed text needs no model: it is reported without a call.
    [identical] = reports(owner, same)["items"]
    assert identical["status"] == "NO_CHANGES"
    assert identical["provenance"] is None


def test_assistance_is_stale_after_a_newer_version_or_a_changed_model(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    _, _, draft = started_work(app_factory, database)
    provider = ScriptedProvider(summary_reply)
    ai = gateway(provider)
    owner = Actor(app_factory(ai_gateway=ai), "researcher")
    version_id = processed_version(owner, database, submission_store, draft)
    assert request(owner, version_id, "SUMMARY").status_code == 202
    run_jobs(database, ai)
    assert reports(owner, version_id)["items"][0]["stale"] is False

    provider.model_revision = "rev-2"
    [report] = reports(Actor(app_factory(ai_gateway=gateway(provider)), "researcher"), version_id)[
        "items"
    ]
    assert report["stale"] is True
    assert report["stale_reasons"] == ["MODEL_CHANGED"]

    processed_version(owner, database, submission_store, draft)
    [report] = reports(owner, version_id)["items"]
    assert "NEWER_VERSION" in report["stale_reasons"]


# Related-work explanations


def test_related_work_explanations_need_both_works_and_stay_private(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    owner, first = submitted_version(
        app_factory,
        database,
        submission_store,
        owner_name="researcher",
        department="CS",
        text_value="Occupancy sensors schedule heating in teaching buildings.",
    )
    # Each submission's event must reach the search projection before the next relay.
    project_search(database)
    _, second = submitted_version(
        app_factory,
        database,
        submission_store,
        owner_name="researcher",
        department="CS",
        text_value="Occupancy sensors reduce lighting energy in libraries.",
    )
    project_search(database)
    # Mathematics needs its own coordinator to approve the hidden work.
    grant(
        app_factory,
        people["coordinator"],
        "department_coordinator",
        department_id=department_of(Actor(app_factory(), "mathematician")),
    )
    _, hidden = submitted_version(
        app_factory,
        database,
        submission_store,
        owner_name="mathematician",
        department="MATH",
        text_value="Occupancy sensors in mathematics lecture halls.",
    )
    project_search(database)

    def explain(call: ProviderCall) -> object:
        return {
            "explanation": "Both use occupancy sensors to reduce building energy.",
            "source_references": [
                first_reference(call, "work:"),
                first_reference(call, "related:"),
            ],
        }

    ai = gateway(ScriptedProvider(explain))
    owner = Actor(app_factory(ai_gateway=ai), "researcher")
    work_ids: dict[str, str] = {}
    with database.connect() as connection:
        for version in (first, second, hidden):
            work_ids[version["id"]] = str(
                connection.execute(
                    text(
                        "SELECT s.research_work_id FROM submission_versions v "
                        "JOIN submissions s ON s.id = v.submission_id WHERE v.id = :id"
                    ),
                    {"id": version["id"]},
                ).scalar_one()
            )
    work, related, invisible = (work_ids[v["id"]] for v in (first, second, hidden))
    url = f"{API}/research-works/{work}/ai-assistance/related-work"

    def ask(actor: Actor, related_work_id: str) -> Any:
        return actor.client.post(
            url,
            json={"related_work_id": related_work_id},
            headers=csrf(actor.me) | {"Idempotency-Key": uuid4().hex},
        )

    assert ask(owner, invisible).status_code == 404
    assert ask(owner, work).status_code == 422
    assert ask(owner, related).status_code == 202
    run_jobs(database, ai)

    [report] = body(owner.client.get(url))["items"]
    assert report["status"] == "COMPLETE"
    assert report["related_work"] == {"id": related, "title": report["related_work"]["title"]}
    [claim] = report["claims"]
    assert claim["kind"] == "EXPLANATION"
    assert claim["support"] == "SUPPORTED"
    assert {item["reference"].split(":")[0] for item in claim["evidence"]} == {"work", "related"}

    # Private to the requester, even for someone who may see both works.
    coordinator = Actor(app_factory(ai_gateway=ai), "coordinator").act_as(
        "department_coordinator", "CS"
    )
    assert body(coordinator.client.get(url))["items"] == []
    # It is not listed with single-version assistance either.
    assert reports(owner, first["id"])["items"] == []


def test_queued_requests_are_reused_and_the_worker_records_each_once(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    _, _, _, version_id = submitted_work(app_factory, database, submission_store)
    provider = ScriptedProvider(summary_reply)
    ai = gateway(provider)
    owner = Actor(app_factory(ai_gateway=ai), "researcher")

    first = request(owner, version_id, "SUMMARY")
    second = request(owner, version_id, "SUMMARY")

    assert first.status_code == 202
    assert second.status_code == 200 and body(second)["id"] == body(first)["id"]
    assert run_jobs(database, ai) == 1
    assert run_jobs(database, ai) == 0
    assert len(provider.calls) == 1
    assert reports(owner, version_id)["items"][0]["completed_at"] is not None


def test_drafts_stay_with_their_researchers_and_keys_cannot_be_reused(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    _, _, draft = started_work(app_factory, database)
    ai = gateway(ScriptedProvider(summary_reply))
    owner = Actor(app_factory(ai_gateway=ai), "researcher")
    version_id = processed_version(owner, database, submission_store, draft)
    key = uuid4().hex
    assert request(owner, version_id, "SUMMARY", key=key).status_code == 202

    # A coordinator may read submitted versions, not a researcher's unsubmitted draft, so
    # assistance on that draft is hidden from them as well.
    coordinator = Actor(app_factory(ai_gateway=ai), "coordinator").act_as(
        "department_coordinator", "CS"
    )
    listed = coordinator.client.get(f"{API}/submission-versions/{version_id}/ai-assistance")
    asked = request(coordinator, version_id, "SUMMARY")
    assert (listed.status_code, asked.status_code) == (404, 404)

    reused = request(owner, version_id, "METADATA", key=key)
    assert reused.status_code == 409
    assert body(reused)["error"]["code"] == "idempotency_key_reused"
    unknown = request(owner, str(uuid4()), "SUMMARY")
    assert unknown.status_code == 404
    assert count(database, "ai_assistance_reports") == 1


# Review regressions


@pytest.mark.parametrize(
    ("earlier_pages", "later_pages"),
    [
        (
            ("Methods come first.", "Results come second."),
            ("Results come second.", "Methods come first."),
        ),
        (("Repeated caveat.", "Repeated caveat.", "Results."), ("Repeated caveat.", "Results.")),
    ],
    ids=["reordered", "duplicate-removed"],
)
def test_reordered_or_deduplicated_text_is_a_change_not_no_changes(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
    earlier_pages: tuple[str, ...],
    later_pages: tuple[str, ...],
) -> None:
    def changes_reply(call: ProviderCall) -> object:
        return {
            "summary": "The later version reorganises its passages.",
            "source_references": [item.reference for item in call.inputs[:1]],
        }

    _, _, draft = started_work(app_factory, database)
    provider = ScriptedProvider(changes_reply)
    ai = gateway(provider)
    owner = Actor(app_factory(ai_gateway=ai), "researcher")
    earlier = processed_version(owner, database, submission_store, draft, pdf_text(*earlier_pages))
    later = processed_version(owner, database, submission_store, draft, pdf_text(*later_pages))

    assert request(owner, later, "VERSION_CHANGES", compared_version_id=earlier).status_code == 202
    run_jobs(database, ai)

    [report] = reports(owner, later)["items"]
    assert report["status"] == "COMPLETE"
    assert len(provider.calls) == 1
    assert provider.calls[0].inputs


def test_a_comparison_is_hidden_from_readers_of_only_one_version(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    def reply(call: ProviderCall) -> object:
        return {
            "summary": "Draft text quoted from both versions.",
            "source_references": [item.reference for item in call.inputs[:1]],
        }

    _, _, draft = started_work(app_factory, database)
    ai = gateway(ScriptedProvider(reply))
    owner = Actor(app_factory(ai_gateway=ai), "researcher")
    draft_only = processed_version(owner, database, submission_store, draft)
    submitted = processed_version(
        owner, database, submission_store, draft, pdf_text("A different final report.")
    )
    assert submit(owner, draft, submitted, "SUBMIT_DRAFT", 1).status_code == 201
    assert request(owner, submitted, "SUMMARY").status_code == 202
    assert (
        request(owner, submitted, "VERSION_CHANGES", compared_version_id=draft_only).status_code
        == 202
    )
    run_jobs(database, ai)
    assert {item["task"] for item in reports(owner, submitted)["items"]} == {
        "SUMMARY",
        "VERSION_CHANGES",
    }

    # The coordinator may read the submitted version but not the unsubmitted draft, so
    # the comparison, which quotes the draft, is not listed for them.
    coordinator = Actor(app_factory(ai_gateway=ai), "coordinator").act_as(
        "department_coordinator", "CS"
    )
    assert [item["task"] for item in reports(coordinator, submitted)["items"]] == ["SUMMARY"]


def test_status_reflects_the_outcomes_the_worker_recorded(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    _, _, _, version_id = submitted_work(app_factory, database, submission_store)
    # The API and the worker hold separate gateways, as in the Compose deployment.
    api = Actor(app_factory(ai_gateway=gateway(ScriptedProvider(summary_reply))), "researcher")
    failing = gateway(ScriptedProvider(replying(AIProviderError("unavailable"))))
    healthy = gateway(ScriptedProvider(summary_reply))

    assert body(api.client.get(f"{API}/ai-assistance/status"))["state"] == "available"
    assert request(api, version_id, "SUMMARY").status_code == 202
    run_jobs(database, failing)

    assert body(api.client.get(f"{API}/ai-assistance/status"))["state"] == "unavailable"
    assert reports(api, version_id)["state"] == "unavailable"

    assert request(api, version_id, "SUMMARY").status_code == 202
    run_jobs(database, healthy)
    assert body(api.client.get(f"{API}/ai-assistance/status"))["state"] == "available"


def test_a_concurrent_request_with_the_same_key_returns_the_winner(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.research_knowledge import assistance

    _, _, _, version_id = submitted_work(app_factory, database, submission_store)
    ai = gateway(ScriptedProvider(summary_reply))
    owner = Actor(app_factory(ai_gateway=ai), "researcher")
    key = uuid4().hex
    first = request(owner, version_id, "SUMMARY", key=key)
    assert first.status_code == 202
    # Completed, so the queued-request reuse can't answer for the racing request.
    run_jobs(database, ai)

    # The losing request checked for the key before the winner committed.
    real_keyed = assistance._keyed  # pyright: ignore[reportPrivateUsage]
    missed = {"done": False}

    def keyed_after_race(*args: Any, **kwargs: Any) -> Any:
        if not missed["done"]:
            missed["done"] = True
            return None
        return real_keyed(*args, **kwargs)

    monkeypatch.setattr(assistance, "_keyed", keyed_after_race)
    raced = request(owner, version_id, "SUMMARY", key=key)
    reused = request(owner, version_id, "METADATA", key=key)

    assert raced.status_code == 200, raced.text
    assert body(raced)["id"] == body(first)["id"]
    assert reused.status_code == 409
    assert count(database, "ai_assistance_reports") == 1
