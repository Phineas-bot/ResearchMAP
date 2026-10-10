# pyright: reportMissingParameterType=false, reportUnknownArgumentType=false, reportUnknownParameterType=false

import os
from collections.abc import Mapping
from dataclasses import replace
from datetime import timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from api_support import API, body, csrf
from conftest import BACKEND_ROOT
from research_support import Actor, approved_work, grant, moved, science
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from submission_support import open_submission, pdf_bytes, scan, submit, uploaded

from app.documents_submissions.jobs import submission_outbox_handlers
from app.documents_submissions.processing_jobs import (
    processing_job_handlers,
    processing_outbox_handlers,
)
from app.documents_submissions.public import AdvisorySpan, ComplianceSource
from app.documents_submissions.storage import SubmissionFileStore
from app.identity.public import utc_now
from app.integrations.documents import ExtractedDocument, ExtractedPage
from app.quality_integrity.compliance import evaluate_rules, queue_automatic
from app.quality_integrity.jobs import compliance_job_handlers, compliance_outbox_handlers
from app.quality_integrity.tables import standard_activations
from app.system.work import (
    combine_job_handlers,
    combine_outbox_handlers,
    relay_outbox,
    run_next_job,
)
from app.worker import worker_outbox_handlers

pytestmark = pytest.mark.postgres


class StubDocumentParser:
    name = "stub-parser"
    version = "1.0"
    configuration: Mapping[str, object] = {"normalization": "researchmap-text-v1"}

    def __init__(self, result: ExtractedDocument) -> None:
        self.result = result

    def extract(self, storage_id: str, media_type: str, request_id: str) -> ExtractedDocument:
        return self.result


def standard_payload(faculty_id: str) -> dict[str, object]:
    return {
        "faculty_id": faculty_id,
        "research_type": "BSC_PROJECT",
        "submission_requirement_code": "DRAFT_REPORT",
        "rules_schema_version": 1,
        "rules": [
            {
                "id": "required-methodology",
                "type": "REQUIRED_SECTION",
                "severity": "ERROR",
                "title": "Methodology section",
                "section_title": "Methodology",
            },
            {
                "id": "minimum-references",
                "type": "MIN_REFERENCE_COUNT",
                "severity": "WARNING",
                "title": "Minimum references",
                "minimum": 3,
            },
            {
                "id": "maximum-pages",
                "type": "MAX_PDF_PAGE_COUNT",
                "severity": "WARNING",
                "title": "Maximum pages",
                "maximum": 60,
            },
        ],
    }


def faculty_dean(app_factory, database: Engine, people: dict[str, UUID]) -> Actor:
    grant(
        app_factory,
        people["mathematician"],
        "faculty_administrator",
        faculty_id=science(database),
    )
    return Actor(app_factory(), "mathematician").act_as("faculty_administrator")


def create_standard(
    app_factory, database: Engine, people: dict[str, UUID]
) -> tuple[Actor, dict[str, Any]]:
    dean = faculty_dean(app_factory, database, people)
    response = dean.client.post(
        f"{API}/standard-profiles",
        json=standard_payload(str(science(database))),
        headers=csrf(dean.me),
    )
    assert response.status_code == 201, response.text
    return dean, body(response)


def test_only_scoped_faculty_administrator_can_create_standard_draft(
    app_factory, database, people
) -> None:
    faculty_id = str(science(database))
    system = Actor(app_factory(), "admin").act_as("system_administrator")
    denied = system.client.post(
        f"{API}/standard-profiles",
        json=standard_payload(faculty_id),
        headers=csrf(system.me),
    )
    assert denied.status_code == 403
    assert body(denied)["error"]["code"] == "forbidden"

    dean = faculty_dean(app_factory, database, people)
    created = dean.client.post(
        f"{API}/standard-profiles",
        json=standard_payload(faculty_id),
        headers=csrf(dean.me),
    )
    assert created.status_code == 201, created.text
    result = body(created)
    assert result["scope"] == {
        "faculty_id": faculty_id,
        "research_type": "BSC_PROJECT",
        "submission_requirement_code": "DRAFT_REPORT",
    }
    assert result["version"] == 1
    assert result["status"] == "DRAFT"
    assert [rule["id"] for rule in result["rules"]] == [
        "required-methodology",
        "minimum-references",
        "maximum-pages",
    ]


def test_validation_freezes_version_and_activation_is_append_only_and_monotonic(
    app_factory, database, people
) -> None:
    dean, draft = create_standard(app_factory, database, people)
    validated = dean.client.post(
        f"{API}/standard-versions/{draft['id']}/validate", headers=csrf(dean.me)
    )
    assert validated.status_code == 200, validated.text
    assert body(validated)["status"] == "VALIDATED"

    frozen = dean.client.patch(
        f"{API}/standard-versions/{draft['id']}",
        json={
            "rules_schema_version": 1,
            "rules": standard_payload(str(science(database)))["rules"],
        },
        headers=csrf(dean.me),
    )
    assert frozen.status_code == 409
    assert body(frozen)["error"]["code"] == "standard_version_frozen"

    now = utc_now()
    backdated = dean.client.post(
        f"{API}/standard-versions/{draft['id']}/activations",
        json={
            "effective_at": (now - timedelta(minutes=1)).isoformat(),
            "rationale": "Use this faculty standard.",
        },
        headers=csrf(dean.me),
    )
    assert backdated.status_code == 422
    assert body(backdated)["error"]["code"] == "backdated_activation"

    effective_at = now + timedelta(hours=1)
    activated = dean.client.post(
        f"{API}/standard-versions/{draft['id']}/activations",
        json={"effective_at": effective_at.isoformat(), "rationale": "Use this faculty standard."},
        headers=csrf(dean.me),
    )
    assert activated.status_code == 201, activated.text

    next_version = dean.client.post(
        f"{API}/standard-profiles/{draft['profile_id']}/versions", headers=csrf(dean.me)
    )
    assert next_version.status_code == 201, next_version.text
    second = body(next_version)
    assert second["version"] == 2
    assert (
        dean.client.post(
            f"{API}/standard-versions/{second['id']}/validate", headers=csrf(dean.me)
        ).status_code
        == 200
    )
    non_monotonic = dean.client.post(
        f"{API}/standard-versions/{second['id']}/activations",
        json={
            "effective_at": effective_at.isoformat(),
            "rationale": "Replace the earlier standard.",
        },
        headers=csrf(dean.me),
    )
    assert non_monotonic.status_code == 409
    assert body(non_monotonic)["error"]["code"] == "activation_not_monotonic"

    faculty = str(science(database))
    listed = body(dean.client.get(f"{API}/standard-profiles", params={"faculty_id": faculty}))
    by_version = {item["version"]: item for item in listed["items"]}
    assert by_version[1]["activation"]["id"] == body(activated)["id"]
    assert by_version[1]["activation"]["rationale"] == "Use this faculty standard."
    assert by_version[2]["activation"] is None
    # Other members of the faculty read activated versions only.
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")
    readable = body(
        coordinator.client.get(f"{API}/standard-profiles", params={"faculty_id": faculty})
    )
    assert [item["version"] for item in readable["items"]] == [1]

    with pytest.raises(DBAPIError), database.begin() as connection:
        connection.execute(
            text("UPDATE standard_versions SET rules = '[]'::jsonb WHERE id = :id"),
            {"id": draft["id"]},
        )
    with pytest.raises(DBAPIError), database.begin() as connection:
        connection.execute(
            text("DELETE FROM standard_activations WHERE id = :id"),
            {"id": body(activated)["id"]},
        )
    with database.connect() as connection:
        actions = (
            connection.execute(
                text(
                    "SELECT action FROM audit_records WHERE resource_id = :id "
                    "ORDER BY occurred_at, id"
                ),
                {"id": draft["id"]},
            )
            .scalars()
            .all()
        )
    assert actions == [
        "standard_version.drafted",
        "standard_version.validated",
        "standard_version.activated",
    ]


def test_rule_engine_preserves_order_and_uses_not_evaluated_for_unusable_evidence() -> None:
    source = ComplianceSource(
        submission_version_id=uuid4(),
        submission_id=uuid4(),
        research_work_id=uuid4(),
        faculty_id=uuid4(),
        research_type="BSC_PROJECT",
        submission_requirement_code="DRAFT_REPORT",
        media_type="application/pdf",
        source_sha256="a" * 64,
        submitted_at=None,
        processing_run_id=uuid4(),
        text_sha256="b" * 64,
        page_count=61,
        sections=(AdvisorySpan(1, "Methodology", 2, 0, 11, "UNVERIFIED"),),
        references=(AdvisorySpan(1, "[1] Source", 3, 0, 10, "UNVERIFIED"),),
    )
    rules = tuple(cast(list[dict[str, Any]], standard_payload(str(uuid4()))["rules"]))
    findings = evaluate_rules(source, rules)
    assert [item.rule_id for item in findings] == [
        "required-methodology",
        "minimum-references",
        "maximum-pages",
    ]
    assert [item.outcome for item in findings] == ["PASS", "FAIL", "FAIL"]
    assert findings[0].advisory_evidence is True
    assert findings[0].evidence["validation_state"] == "UNVERIFIED"

    unavailable = evaluate_rules(
        replace(
            source,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            page_count=0,
            sections=(),
            references=(),
        ),
        rules,
    )
    assert [item.outcome for item in unavailable] == [
        "NOT_EVALUATED",
        "NOT_EVALUATED",
        "NOT_EVALUATED",
    ]


def _active_standard(app_factory, database: Engine, people: dict[str, UUID]) -> dict[str, Any]:
    dean, draft = create_standard(app_factory, database, people)
    validated = dean.client.post(
        f"{API}/standard-versions/{draft['id']}/validate", headers=csrf(dean.me)
    )
    assert validated.status_code == 200, validated.text
    with database.begin() as connection:
        connection.execute(
            standard_activations.insert().values(
                id=uuid4(),
                profile_id=UUID(draft["profile_id"]),
                standard_version_id=UUID(draft["id"]),
                effective_at=utc_now() - timedelta(days=1),
                rationale="Approved test standard activation.",
                activated_by=people["mathematician"],
                activated_at=utc_now() - timedelta(days=1),
            )
        )
    return draft


def _complete_unsubmitted_version(
    app_factory,
    database: Engine,
    submission_store: SubmissionFileStore,
) -> tuple[Actor, str, dict[str, Any]]:
    work_id = approved_work(app_factory)
    assert relay_outbox(database, submission_outbox_handlers(), batch_size=200) >= 1
    owner = Actor(app_factory(), "researcher")
    moved(owner, work_id, "START_DRAFT_SUBMISSION", 0)
    submission_id = open_submission(owner, work_id)
    version = uploaded(owner, submission_id, pdf_bytes("Compliance source"))
    assert scan(database, submission_store) == ["succeeded"]
    assert relay_outbox(database, processing_outbox_handlers(), batch_size=200) >= 1
    parser = StubDocumentParser(
        ExtractedDocument(
            kind="pdf",
            pages=(
                ExtractedPage(1, "Introduction\nMethodology\nStudy details"),
                ExtractedPage(2, "References\n[1] Source"),
            ),
            text=None,
            warnings=(),
        )
    )
    assert (
        run_next_job(
            database,
            processing_job_handlers(submission_store, parser),
            worker_id="rm040-processing",
            lease_seconds=60,
        )
        == "succeeded"
    )
    return owner, submission_id, version


def test_range_rules_and_tolerant_headings_run_on_the_extracted_text(
    app_factory,
    database,
    people,
    submission_store: SubmissionFileStore,
) -> None:
    """RM-107 end to end: a standard with the new rule types checks a real extraction."""
    dean = faculty_dean(app_factory, database, people)
    payload = {
        **standard_payload(str(science(database))),
        "rules": [
            {
                "id": "literature",
                "type": "REQUIRED_SECTION",
                "severity": "ERROR",
                "title": "Literature review",
                "section_title": "Literature Review",
                "alternatives": ["Related Work"],
            },
            {"id": "pages", "type": "PDF_PAGE_COUNT", "title": "Pages", "minimum": 3},
            {
                "id": "abstract",
                "type": "ABSTRACT_WORD_COUNT",
                "title": "Abstract length",
                "minimum": 5,
                "maximum": 300,
            },
            {"id": "keywords", "type": "KEYWORD_COUNT", "title": "Keywords", "maximum": 2},
        ],
    }
    created = dean.client.post(f"{API}/standard-profiles", json=payload, headers=csrf(dean.me))
    assert created.status_code == 201, created.text
    draft = body(created)
    assert draft["rules"][1] == {
        "id": "pages",
        "type": "PDF_PAGE_COUNT",
        "title": "Pages",
        "minimum": 3,
    }
    validated = dean.client.post(
        f"{API}/standard-versions/{draft['id']}/validate", headers=csrf(dean.me)
    )
    assert validated.status_code == 200, validated.text
    with database.begin() as connection:
        connection.execute(
            standard_activations.insert().values(
                id=uuid4(),
                profile_id=UUID(draft["profile_id"]),
                standard_version_id=UUID(draft["id"]),
                effective_at=utc_now() - timedelta(days=1),
                rationale="Approved RM-107 test standard.",
                activated_by=people["mathematician"],
                activated_at=utc_now() - timedelta(days=1),
            )
        )
    work_id = approved_work(app_factory)
    assert relay_outbox(database, submission_outbox_handlers(), batch_size=200) >= 1
    owner = Actor(app_factory(), "researcher")
    moved(owner, work_id, "START_DRAFT_SUBMISSION", 0)
    submission_id = open_submission(owner, work_id)
    version = uploaded(owner, submission_id, pdf_bytes("Thesis"))
    assert scan(database, submission_store) == ["succeeded"]
    assert relay_outbox(database, processing_outbox_handlers(), batch_size=200) >= 1
    parser = StubDocumentParser(
        ExtractedDocument(
            kind="pdf",
            pages=(
                ExtractedPage(
                    1,
                    "Abstract\nWe schedule heating with occupancy sensors.\n"
                    "Keywords: energy; sensors; scheduling",
                ),
                ExtractedPage(2, "Chapter 2 — Related Work\nEarlier studies."),
            ),
            text=None,
            warnings=(),
        )
    )
    assert (
        run_next_job(
            database,
            processing_job_handlers(submission_store, parser),
            worker_id="rm107-processing",
            lease_seconds=60,
        )
        == "succeeded"
    )
    queued = owner.client.post(
        f"{API}/submission-versions/{version['id']}/compliance-checks",
        headers=csrf(owner.me) | {"Idempotency-Key": "rm107-check"},
    )
    assert queued.status_code == 202, queued.text
    assert (
        run_next_job(
            database, compliance_job_handlers(), worker_id="rm107-compliance", lease_seconds=60
        )
        == "succeeded"
    )

    report = owner.client.get(f"{API}/submission-versions/{version['id']}/compliance-reports")
    [run] = body(report)["items"]
    assert run["status"] == "COMPLETE"
    assert run["engine_version"] == "researchmap-compliance-v2"
    found = {item["rule_id"]: item for item in run["findings"]}
    assert (found["literature"]["outcome"], found["literature"]["severity"]) == ("PASS", "ERROR")
    assert found["literature"]["evidence"]["spans"][0]["page_number"] == 2
    assert (found["pages"]["outcome"], found["pages"]["severity"]) == ("FAIL", "ERROR")
    assert found["pages"]["actual_value"] == {"count": 2}
    assert (found["abstract"]["outcome"], found["abstract"]["actual_value"]) == (
        "PASS",
        {"count": 6},
    )
    assert (found["keywords"]["outcome"], found["keywords"]["severity"]) == ("FAIL", "WARNING")
    assert found["keywords"]["actual_value"]["keywords"] == ["energy", "sensors", "scheduling"]


def test_pre_submission_check_is_idempotent_and_no_standard_is_explicit(
    app_factory,
    database,
    people,
    submission_store: SubmissionFileStore,
) -> None:
    _active_standard(app_factory, database, people)
    owner, _submission_id, version = _complete_unsubmitted_version(
        app_factory, database, submission_store
    )
    first = owner.client.post(
        f"{API}/submission-versions/{version['id']}/compliance-checks",
        headers=csrf(owner.me) | {"Idempotency-Key": "pre-check-one"},
    )
    assert first.status_code == 202, first.text
    replay = owner.client.post(
        f"{API}/submission-versions/{version['id']}/compliance-checks",
        headers=csrf(owner.me) | {"Idempotency-Key": "pre-check-one"},
    )
    same_inputs = owner.client.post(
        f"{API}/submission-versions/{version['id']}/compliance-checks",
        headers=csrf(owner.me) | {"Idempotency-Key": "pre-check-two"},
    )
    assert body(replay)["id"] == body(first)["id"]
    assert body(same_inputs)["id"] == body(first)["id"]
    assert body(first)["run_kind"] == "PRE_SUBMISSION"

    outsider = Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")
    hidden = outsider.client.post(
        f"{API}/submission-versions/{version['id']}/compliance-checks",
        headers=csrf(outsider.me) | {"Idempotency-Key": "not-allowed"},
    )
    assert hidden.status_code == 404


def test_no_applicable_standard_is_not_an_empty_pass(
    app_factory,
    database,
    people,
    submission_store: SubmissionFileStore,
) -> None:
    owner, _submission_id, version = _complete_unsubmitted_version(
        app_factory, database, submission_store
    )
    response = owner.client.post(
        f"{API}/submission-versions/{version['id']}/compliance-checks",
        headers=csrf(owner.me) | {"Idempotency-Key": "no-standard"},
    )
    assert response.status_code == 202, response.text
    report = body(response)
    assert report["status"] == "NO_APPLICABLE_STANDARD"
    assert report["standard_version_id"] is None
    assert report["activation_id"] is None
    assert report["findings"] == []


def test_retry_creates_new_run_and_keeps_failed_run_immutable(
    app_factory,
    database,
    people,
    submission_store: SubmissionFileStore,
) -> None:
    _active_standard(app_factory, database, people)
    owner, _submission_id, version = _complete_unsubmitted_version(
        app_factory, database, submission_store
    )
    queued = owner.client.post(
        f"{API}/submission-versions/{version['id']}/compliance-checks",
        headers=csrf(owner.me) | {"Idempotency-Key": "pre-failure"},
    )
    assert queued.status_code == 202, queued.text
    failed_id = body(queued)["id"]
    now = utc_now()
    with database.begin() as connection:
        connection.execute(
            text(
                "UPDATE compliance_runs SET status = 'PROCESSING', started_at = :now WHERE id = :id"
            ),
            {"id": failed_id, "now": now},
        )
        connection.execute(
            text(
                "UPDATE compliance_runs SET status = 'FAILED', failure_code = "
                "'evaluation_unavailable', failure_retryable = true, completed_at = :now "
                "WHERE id = :id"
            ),
            {"id": failed_id, "now": now},
        )
    retried = owner.client.post(
        f"{API}/compliance-runs/{failed_id}/retries",
        headers=csrf(owner.me) | {"Idempotency-Key": "retry-one"},
    )
    assert retried.status_code == 202, retried.text
    retry = body(retried)
    assert retry["id"] != failed_id
    assert retry["retry_of_run_id"] == failed_id
    assert retry["input_digest"] == body(queued)["input_digest"]
    original = owner.client.get(f"{API}/compliance-runs/{failed_id}")
    assert body(original)["status"] == "FAILED"
    assert body(original)["can_retry"] is False

    # A failed run is retried once: another key returns the same retry, never a second one.
    again = owner.client.post(
        f"{API}/compliance-runs/{failed_id}/retries",
        headers=csrf(owner.me) | {"Idempotency-Key": "retry-two"},
    )
    assert again.status_code == 202, again.text
    assert body(again)["id"] == retry["id"]
    reused = owner.client.post(
        f"{API}/compliance-runs/{failed_id}/retries",
        headers=csrf(owner.me) | {"Idempotency-Key": "pre-failure"},
    )
    assert reused.status_code == 409
    assert body(reused)["error"]["code"] == "idempotency_key_reused"
    with pytest.raises(DBAPIError), database.begin() as connection:
        connection.execute(
            text("UPDATE compliance_runs SET status = 'QUEUED' WHERE id = :id"),
            {"id": failed_id},
        )


def test_submitted_complete_extraction_queues_one_reproducible_visible_report(
    app_factory,
    database,
    people,
    submission_store: SubmissionFileStore,
) -> None:
    standard = _active_standard(app_factory, database, people)
    work_id = approved_work(app_factory)
    assert relay_outbox(database, submission_outbox_handlers(), batch_size=200) >= 1
    owner = Actor(app_factory(), "researcher")
    moved(owner, work_id, "START_DRAFT_SUBMISSION", 0)
    submission_id = open_submission(owner, work_id)
    version = uploaded(owner, submission_id, pdf_bytes("Compliance source"))
    assert scan(database, submission_store) == ["succeeded"]
    assert relay_outbox(database, processing_outbox_handlers(), batch_size=200) >= 1
    parser = StubDocumentParser(
        ExtractedDocument(
            kind="pdf",
            pages=(
                ExtractedPage(1, "Introduction\nMethodology\nStudy details"),
                ExtractedPage(2, "References\n[1] Source"),
            ),
            text=None,
            warnings=(),
        )
    )
    assert (
        run_next_job(
            database,
            processing_job_handlers(submission_store, parser),
            worker_id="rm040-processing",
            lease_seconds=60,
        )
        == "succeeded"
    )
    submitted = submit(owner, submission_id, version["id"], "SUBMIT_DRAFT", 1)
    assert submitted.status_code == 201, submitted.text

    # Completion and submission may arrive in either order. Both converge on one run.
    assert relay_outbox(database, compliance_outbox_handlers(), batch_size=200) >= 2
    assert (
        run_next_job(
            database,
            compliance_job_handlers(),
            worker_id="rm040-compliance",
            lease_seconds=60,
        )
        == "succeeded"
    )

    report = owner.client.get(f"{API}/submission-versions/{version['id']}/compliance-reports")
    assert report.status_code == 200, report.text
    [run] = body(report)["items"]
    assert run["status"] == "COMPLETE"
    assert run["run_kind"] == "SUBMITTED"
    assert run["standard_version_id"] == standard["id"]
    assert len(run["input_digest"]) == 64
    assert [finding["outcome"] for finding in run["findings"]] == [
        "PASS",
        "FAIL",
        "PASS",
    ]
    assert [finding["ordinal"] for finding in run["findings"]] == [1, 2, 3]
    assert run["findings"][0]["advisory_evidence"] is True

    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")
    assert (
        coordinator.client.get(
            f"{API}/submission-versions/{version['id']}/compliance-reports"
        ).status_code
        == 200
    )
    system = Actor(app_factory(), "admin").act_as("system_administrator")
    assert (
        system.client.get(
            f"{API}/submission-versions/{version['id']}/compliance-reports"
        ).status_code
        == 404
    )
    with database.connect() as connection:
        counts = connection.execute(
            text(
                "SELECT count(*), count(DISTINCT input_digest) FROM compliance_runs "
                "WHERE submission_version_id = :version"
            ),
            {"version": version["id"]},
        ).one()
    assert counts == (1, 1)

    # A later activation never rewrites or reruns the historical report.
    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")
    second = body(
        dean.client.post(
            f"{API}/standard-profiles/{standard['profile_id']}/versions", headers=csrf(dean.me)
        )
    )
    assert (
        dean.client.post(
            f"{API}/standard-versions/{second['id']}/validate", headers=csrf(dean.me)
        ).status_code
        == 200
    )
    with database.begin() as connection:
        connection.execute(
            standard_activations.insert().values(
                id=uuid4(),
                profile_id=UUID(standard["profile_id"]),
                standard_version_id=UUID(second["id"]),
                effective_at=utc_now(),
                rationale="A newer faculty standard.",
                activated_by=people["mathematician"],
                activated_at=utc_now(),
            )
        )
        again = queue_automatic(
            connection, UUID(version["id"]), correlation_id=uuid4(), now=utc_now()
        )
    assert again is not None
    assert str(again.id) == run["id"]
    assert str(again.standard_version_id) == standard["id"]
    unchanged = body(owner.client.get(f"{API}/compliance-runs/{run['id']}"))
    assert unchanged["findings"] == run["findings"]


def test_one_event_reaches_every_subscribing_module() -> None:
    calls: list[str] = []
    combined = combine_outbox_handlers(
        {"shared": lambda _c, _e: calls.append("first"), "own": lambda _c, _e: None},
        {"shared": lambda _c, _e: calls.append("second")},
    )
    combined["shared"](cast(Any, None), cast(Any, None))
    assert calls == ["first", "second"]
    assert set(combined) == {"shared", "own"}
    with pytest.raises(ValueError, match="more than one handler"):
        combine_job_handlers({"kind": lambda _c, _j: None}, {"kind": lambda _c, _j: None})


def test_the_worker_delivers_completion_to_metadata_and_compliance(
    app_factory,
    database,
    people,
    submission_store: SubmissionFileStore,
) -> None:
    _active_standard(app_factory, database, people)
    owner, submission_id, version = _complete_unsubmitted_version(
        app_factory, database, submission_store
    )
    submitted = submit(owner, submission_id, version["id"], "SUBMIT_DRAFT", 1)
    assert submitted.status_code == 201, submitted.text

    relay_outbox(database, worker_outbox_handlers(), batch_size=200)

    with database.connect() as connection:
        candidates = connection.execute(
            text("SELECT count(*) FROM metadata_candidates WHERE submission_version_id = :v"),
            {"v": version["id"]},
        ).scalar_one()
        runs = connection.execute(
            text("SELECT count(*) FROM compliance_runs WHERE submission_version_id = :v"),
            {"v": version["id"]},
        ).scalar_one()
    assert candidates == 3
    assert runs == 1


def test_the_downgrade_refuses_to_discard_standards(app_factory, database, people) -> None:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", os.environ["TEST_DATABASE_URL"].replace("%", "%%"))
    command.downgrade(config, "20261005_0014")
    command.upgrade(config, "head")
    create_standard(app_factory, database, people)

    with pytest.raises(RuntimeError, match="requires empty"):
        command.downgrade(config, "20261005_0014")
    with database.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM standard_versions")).scalar_one() == 1
