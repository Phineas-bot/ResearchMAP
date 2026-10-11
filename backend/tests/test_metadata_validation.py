"""Metadata candidates and their human validation (RM-033)."""

import os
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from api_support import API, PASSWORD, body, csrf, error_without_request_id
from conftest import BACKEND_ROOT, AppFactory
from research_support import Actor, approved_work, grant, moved, person, reviewed, science
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from submission_support import open_submission, pdf_bytes, scan, submit, uploaded

from app.documents_submissions import metadata as metadata_module
from app.documents_submissions.events import DOCUMENT_PROCESSING_COMPLETED
from app.documents_submissions.jobs import submission_outbox_handlers
from app.documents_submissions.metadata import generate_candidates
from app.documents_submissions.processing import queue_initial_run
from app.documents_submissions.processing_jobs import processing_job_handlers
from app.documents_submissions.storage import SubmissionFileStore
from app.documents_submissions.tables import metadata_candidates
from app.governance_audit.public import audit_trail
from app.identity.cli import seed_demo
from app.identity.public import utc_now
from app.integrations.documents import ExtractedDocument, ExtractedPage
from app.organization.public import find_department_id
from app.system.work import outbox_events, relay_outbox, run_next_job

pytestmark = pytest.mark.postgres

REASON = "The abstract belongs to a different chapter."
REPORT = (
    "Occupancy-aware heating schedules\n"
    "Rui Researcher\n"
    "Abstract\n"
    "Campus buildings use most of the energy.\n"
    "Keywords: energy demand; Sensor networks\n"
    "Introduction\n"
    "Heating dominates."
)


class StubParser:
    name = "stub-parser"
    version = "1.0"
    configuration: Mapping[str, object] = {"normalization": "researchmap-text-v1"}

    def __init__(self, document: ExtractedDocument) -> None:
        self.document = document

    def extract(self, storage_id: str, media_type: str, request_id: str) -> ExtractedDocument:
        return self.document


def pdf_text(*pages: str, warnings: tuple[str, ...] = ()) -> ExtractedDocument:
    return ExtractedDocument(
        kind="pdf",
        pages=tuple(ExtractedPage(number, page) for number, page in enumerate(pages, start=1)),
        text=None,
        warnings=warnings,
    )


def relay(database: Engine) -> None:
    relay_outbox(database, submission_outbox_handlers(), batch_size=200)


def process(
    database: Engine,
    store: SubmissionFileStore,
    version_id: str,
    document: ExtractedDocument | None = None,
) -> str:
    """Run RM-032 processing with a stub parser, then relay its completion event."""
    with database.begin() as connection:
        run_id = queue_initial_run(
            connection, UUID(version_id), correlation_id=uuid4(), now=utc_now(), max_attempts=3
        )
    handlers = processing_job_handlers(store, StubParser(document or pdf_text(REPORT)))
    assert run_next_job(database, handlers, worker_id="metadata-test", lease_seconds=60) == (
        "succeeded"
    )
    relay(database)
    return str(run_id)


def started_work(app_factory: AppFactory, database: Engine) -> tuple[str, Actor, str]:
    work_id = approved_work(app_factory)
    relay(database)
    owner = Actor(app_factory(), "researcher")
    moved(owner, work_id, "START_DRAFT_SUBMISSION", 0)
    return work_id, owner, open_submission(owner, work_id)


def processed_version(
    owner: Actor,
    database: Engine,
    store: SubmissionFileStore,
    submission_id: str,
    document: ExtractedDocument | None = None,
) -> str:
    version = uploaded(owner, submission_id, pdf_bytes(f"Report {uuid4().hex}"))
    scan(database, store)
    process(database, store, version["id"], document)
    return str(version["id"])


def submitted_work(
    app_factory: AppFactory,
    database: Engine,
    store: SubmissionFileStore,
    document: ExtractedDocument | None = None,
) -> tuple[str, Actor, str, str]:
    """A BSc work whose processed draft has been submitted."""
    work_id, owner, draft = started_work(app_factory, database)
    version_id = processed_version(owner, database, store, draft, document)
    response = submit(owner, draft, version_id, "SUBMIT_DRAFT", 1)
    assert response.status_code == 201, response.text
    return work_id, owner, draft, version_id


def metadata(actor: Actor, work_id: str) -> Any:
    response = actor.client.get(f"{API}/research-works/{work_id}/metadata")
    assert response.status_code == 200, response.text
    return body(response)


def candidates(actor: Actor, work_id: str) -> dict[tuple[int, str], dict[str, Any]]:
    """Visible candidates by (version number, field), newest run per pair."""
    found: dict[tuple[int, str], dict[str, Any]] = {}
    for submission in metadata(actor, work_id)["submissions"]:
        for item in submission["candidates"]:
            found.setdefault((item["source"]["version_number"], item["field"]), item)
    return found


def decide(
    actor: Actor, candidate_id: str, decision: str, *, key: str | None = None, **extra: Any
) -> Any:
    return actor.client.post(
        f"{API}/metadata-candidates/{candidate_id}/decisions",
        json={"decision": decision, **extra},
        headers=csrf(actor.me) | {"Idempotency-Key": key or uuid4().hex},
    )


def count(database: Engine, table: str) -> int:
    with database.connect() as connection:
        return connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()


def test_a_complete_run_yields_one_traceable_candidate_per_field(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft = started_work(app_factory, database)
    version_id = processed_version(
        owner, database, submission_store, draft, pdf_text(REPORT, "References\n[1] Source")
    )

    found = candidates(owner, work_id)

    title = found[(1, "TITLE")]
    assert (title["outcome"], title["confidence"], title["extracted_value"]) == (
        "FOUND",
        "POSITIONAL",
        "Occupancy-aware heating schedules",
    )
    assert title["source"] | {"processing_run_id": None} == {
        "submission_version_id": version_id,
        "version_number": 1,
        "processing_run_id": None,
        "page_number": 1,
        "start_offset": 0,
        "end_offset": 33,
    }
    assert title["extractor"] == {"name": "heuristic-metadata", "version": "1"}
    assert found[(1, "ABSTRACT")]["extracted_value"] == "Campus buildings use most of the energy."
    keywords = found[(1, "KEYWORDS")]
    assert keywords["extracted_value"] == "energy demand; Sensor networks"
    assert keywords["normalized_keywords"] == ["energy demand", "Sensor networks"]
    # A draft: participants see it, but nothing from it can be decided yet.
    assert all(item["status"] == "PENDING" for item in found.values())
    assert not any(item["submitted"] or item["can_decide"] for item in found.values())
    with database.connect() as connection:
        events = connection.execute(
            select(outbox_events.c.payload).where(
                outbox_events.c.event_type == DOCUMENT_PROCESSING_COMPLETED
            )
        ).scalars()
        [payload] = list(events)
    assert set(payload) == {"processing_run_id", "submission_version_id"}

    # Redelivery adds nothing, and the database keeps one result per run and field.
    with database.begin() as connection:
        assert (
            generate_candidates(
                connection, UUID(title["source"]["processing_run_id"]), now=utc_now()
            )
            == 0
        )
    assert count(database, "metadata_candidates") == 3
    with pytest.raises(IntegrityError), database.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO metadata_candidates SELECT gen_random_uuid(), processing_run_id,"
                " submission_version_id, submission_id, research_work_id, field, outcome,"
                " confidence, extracted_value, normalized_keywords, page_number, start_offset,"
                " end_offset, extractor_name, extractor_version, created_at"
                " FROM metadata_candidates LIMIT 1"
            )
        )


def test_only_complete_runs_yield_candidates_and_absent_fields_are_not_found(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft = started_work(app_factory, database)
    processed_version(
        owner,
        database,
        submission_store,
        draft,
        pdf_text("Draft chapter", warnings=("page_text_missing",)),
    )
    assert count(database, "metadata_candidates") == 0

    processed_version(owner, database, submission_store, draft, pdf_text("Title: Air sensors"))

    found = candidates(owner, work_id)
    assert found[(2, "TITLE")]["confidence"] == "LABELED"
    for field in ("ABSTRACT", "KEYWORDS"):
        missing = found[(2, field)]
        assert (missing["outcome"], missing["confidence"], missing["extracted_value"]) == (
            "NOT_FOUND",
            "NOT_APPLICABLE",
            None,
        )
        assert missing["source"]["start_offset"] is None


def test_decisions_record_the_validator_and_only_accept_or_correct_change_metadata(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft, _ = submitted_work(app_factory, database, submission_store)
    found = candidates(owner, work_id)
    assert all(item["can_decide"] for item in found.values())

    accepted = decide(owner, found[(1, "TITLE")]["id"], "ACCEPT")
    short = decide(owner, found[(1, "ABSTRACT")]["id"], "REJECT", rationale="  too short  ")
    rejected = decide(owner, found[(1, "ABSTRACT")]["id"], "REJECT", rationale=f"  {REASON} ")
    corrected = decide(
        owner,
        found[(1, "KEYWORDS")]["id"],
        "CORRECT",
        corrected_keywords=[" Energy  demand", "energy demand", "Heating control"],
        rationale="Adds the control focus.",
    )

    assert accepted.status_code == 201, accepted.text
    assert body(accepted)["validated"]["value"] == "Occupancy-aware heating schedules"
    assert body(accepted)["decision"]["decided_by"]["display_name"] == "Rui Researcher"
    assert body(accepted)["decision"]["decided_as"] == "researcher"
    assert short.status_code == 422
    assert error_without_request_id(short)["details"]["field_errors"][0]["field"] == "rationale"
    assert rejected.status_code == 201, rejected.text
    assert body(rejected)["decision"]["rationale"] == REASON
    assert body(rejected)["validated"] is None
    assert corrected.status_code == 201, corrected.text
    assert body(corrected)["validated"]["keywords"] == ["Energy demand", "Heating control"]

    view = metadata(owner, work_id)
    assert view["registered_title"] == "Campus energy study (BSC_PROJECT)"
    [submission] = [item for item in view["submissions"] if item["submission_id"] == draft]
    assert submission["validated_document_title"]["value"] == ("Occupancy-aware heating schedules")
    assert submission["validated_abstract"] is None
    assert submission["validated_keywords"]["revision"] == 1
    statuses = {item["field"]: item["status"] for item in submission["candidates"]}
    assert statuses == {"TITLE": "ACCEPTED", "ABSTRACT": "REJECTED", "KEYWORDS": "CORRECTED"}
    # The original suggestion survives beside the correction.
    keywords = next(item for item in submission["candidates"] if item["field"] == "KEYWORDS")
    assert keywords["normalized_keywords"] == ["energy demand", "Sensor networks"]
    assert owner.client.get(f"{API}/research-works/{work_id}").json()["title"] == (
        "Campus energy study (BSC_PROJECT)"
    )
    with database.connect() as connection:
        trail = audit_trail(connection, resource_id=UUID(found[(1, "ABSTRACT")]["id"]))
        payloads = list(
            connection.execute(
                select(outbox_events.c.payload).where(
                    outbox_events.c.event_type
                    == "documents_submissions.submission_metadata_decided"
                )
            ).scalars()
        )
    assert [record.action for record in trail] == ["metadata_candidate.rejected"]
    assert "rationale" not in trail[0].details
    assert len(payloads) == 3
    assert not any("Occupancy" in str(item) or "Heating" in str(item) for item in payloads)


def test_nothing_found_can_be_corrected_or_rejected_but_not_accepted(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, _, _ = submitted_work(
        app_factory, database, submission_store, pdf_text("Title: Air sensors")
    )
    found = candidates(owner, work_id)

    accept = decide(owner, found[(1, "ABSTRACT")]["id"], "ACCEPT")
    empty = decide(owner, found[(1, "ABSTRACT")]["id"], "CORRECT", corrected_value="   ")
    wrong_shape = decide(owner, found[(1, "ABSTRACT")]["id"], "CORRECT", corrected_keywords=["one"])
    corrected = decide(
        owner, found[(1, "ABSTRACT")]["id"], "CORRECT", corrected_value="We measure air."
    )
    rejected = decide(owner, found[(1, "KEYWORDS")]["id"], "REJECT", rationale=REASON)

    assert accept.status_code == 422
    assert error_without_request_id(accept)["code"] == "metadata_nothing_to_accept"
    assert [empty.status_code, wrong_shape.status_code] == [422, 422]
    assert corrected.status_code == 201, corrected.text
    assert body(corrected)["validated"]["value"] == "We measure air."
    assert rejected.status_code == 201, rejected.text


def test_replays_return_the_decision_and_anything_else_after_it_conflicts(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, _, _ = submitted_work(app_factory, database, submission_store)
    title = candidates(owner, work_id)[(1, "TITLE")]["id"]
    key = uuid4().hex

    first = decide(owner, title, "ACCEPT", key=key, rationale="Matches the cover page.")
    replay = decide(owner, title, "ACCEPT", key=key, rationale=" Matches the cover page. ")
    reused = decide(owner, title, "REJECT", key=key, rationale=REASON)
    again = decide(owner, title, "REJECT", rationale=REASON)

    assert first.status_code == 201, first.text
    assert replay.status_code == 200, replay.text
    assert body(replay) == body(first)
    assert error_without_request_id(reused)["code"] == "idempotency_key_reused"
    assert reused.status_code == 409
    assert again.status_code == 409
    assert error_without_request_id(again)["code"] == "metadata_candidate_decided"
    assert count(database, "metadata_decisions") == 1
    assert count(database, "validated_submission_metadata") == 1


def test_concurrent_decisions_record_exactly_one(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, _, _ = submitted_work(app_factory, database, submission_store)
    title = candidates(owner, work_id)[(1, "TITLE")]["id"]
    deciders = [Actor(app_factory(), "researcher"), Actor(app_factory(), "coordinator")]

    def attempt(actor: Actor) -> int:
        return decide(actor, title, "ACCEPT").status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(attempt, deciders))

    assert statuses == [201, 409]
    assert count(database, "metadata_decisions") == 1
    assert count(database, "validated_submission_metadata") == 1


def test_a_failed_commit_leaves_no_decision_revision_or_audit(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    work_id, owner, _, _ = submitted_work(app_factory, database, submission_store)
    title = candidates(owner, work_id)[(1, "TITLE")]["id"]

    def unavailable(*_args: object, **_kwargs: object) -> UUID:
        raise RuntimeError("outbox unavailable")

    monkeypatch.setattr(metadata_module, "append_outbox_event", unavailable)
    with pytest.raises(RuntimeError):
        decide(owner, title, "ACCEPT")

    assert count(database, "metadata_decisions") == 0
    assert count(database, "validated_submission_metadata") == 0
    with database.connect() as connection:
        assert audit_trail(connection, resource_id=UUID(title)) == []
    monkeypatch.undo()
    assert decide(owner, title, "ACCEPT").status_code == 201


def test_draft_candidates_stay_with_participants_and_wait_for_submission(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft = started_work(app_factory, database)
    processed_version(owner, database, submission_store, draft)
    title = candidates(owner, work_id)[(1, "TITLE")]["id"]
    coordinator = Actor(app_factory(), "coordinator")

    early = decide(owner, title, "ACCEPT")
    staff_view = metadata(coordinator, work_id)
    hidden = decide(coordinator, title, "ACCEPT")

    assert early.status_code == 409
    assert error_without_request_id(early)["code"] == "metadata_candidate_not_submitted"
    assert all(item["candidates"] == [] for item in staff_view["submissions"])
    assert staff_view["can_validate"] is True
    assert hidden.status_code == 404
    for outsider in (Actor(app_factory(), "mathematician"), Actor(app_factory(), "admin")):
        assert outsider.client.get(f"{API}/research-works/{work_id}/metadata").status_code == 404
        assert decide(outsider, title, "ACCEPT").status_code == 404
    assert count(database, "metadata_decisions") == 0


@pytest.fixture
def supervisor(app_factory: AppFactory, database: Engine, people: dict[str, UUID]) -> UUID:
    with database.connect() as connection:
        cs = find_department_id(connection, science(database), "CS")
    return person(
        app_factory,
        "sam",
        "Sam Supervisor",
        [{"role_code": "supervisor", "department_id": str(cs)}],
    )


def assign_supervisor(app_factory: AppFactory, work_id: str, user_id: UUID) -> None:
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    response = coordinator.client.post(
        f"{API}/research-works/{work_id}/assignments",
        json={"role": "supervisor", "user_id": str(user_id), "team_revision": 0},
        headers=csrf(coordinator.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 201, response.text


def test_who_may_validate_and_who_only_reads(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    supervisor: UUID,
    submission_store: SubmissionFileStore,
) -> None:
    grant(
        app_factory, people["mathematician"], "faculty_administrator", faculty_id=science(database)
    )
    work_id, owner, _, _ = submitted_work(app_factory, database, submission_store)
    assign_supervisor(app_factory, work_id, supervisor)
    found = candidates(owner, work_id)
    sam = Actor(app_factory(), "sam")
    coordinator = Actor(app_factory(), "coordinator")
    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")

    assert metadata(sam, work_id)["can_validate"] is False
    assert len(candidates(sam, work_id)) == 3
    refused = decide(sam, found[(1, "TITLE")]["id"], "ACCEPT")
    assert refused.status_code == 403
    assert error_without_request_id(refused)["code"] == "metadata_validation_not_permitted"
    assert decide(coordinator, found[(1, "TITLE")]["id"], "ACCEPT").status_code == 201
    assert decide(dean, found[(1, "ABSTRACT")]["id"], "ACCEPT").status_code == 201
    view = metadata(owner, work_id)["submissions"][0]
    assert view["validated_document_title"]["validated_by"]["display_name"] == ("Cora Coordinator")
    assert view["validated_abstract"]["validated_by"]["display_name"] == "Mia Math"


def test_staff_on_their_own_work_validate_only_as_researchers(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    # Cora coordinates Computer Science and also researches there, on this work.
    with database.connect() as connection:
        cs = find_department_id(connection, science(database), "CS")
    grant(app_factory, people["coordinator"], "researcher", department_id=str(cs))
    work_id, owner, _, _ = submitted_work(app_factory, database, submission_store)
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    added = coordinator.client.post(
        f"{API}/research-works/{work_id}/participants",
        json={"user_id": str(people["coordinator"]), "team_revision": 0},
        headers=csrf(coordinator.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert added.status_code == 201, added.text
    found = candidates(owner, work_id)
    as_staff = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    as_researcher = Actor(app_factory(), "coordinator").act_as("researcher")

    refused = decide(as_staff, found[(1, "TITLE")]["id"], "ACCEPT")

    assert refused.status_code == 403
    assert error_without_request_id(refused)["code"] == "metadata_self_validation_forbidden"
    assert metadata(as_staff, work_id)["can_validate"] is False
    assert decide(as_researcher, found[(1, "TITLE")]["id"], "ACCEPT").status_code == 201


def test_research_administrators_validate_completed_work_they_can_see(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    grant(
        app_factory, people["mathematician"], "faculty_administrator", faculty_id=science(database)
    )
    grant(app_factory, people["coordinator"], "research_administrator")
    work_id = approved_work(app_factory, "FACULTY_RESEARCH")
    relay(database)
    owner = Actor(app_factory(), "researcher")
    moved(owner, work_id, "START_OUTPUT_SUBMISSION", 0)
    output = open_submission(owner, work_id)
    version_id = processed_version(owner, database, submission_store, output)
    assert submit(owner, output, version_id, "SUBMIT_OUTPUT", 1).status_code == 201
    archivist = Actor(app_factory(), "coordinator").act_as("research_administrator")
    title = candidates(owner, work_id)[(1, "TITLE")]["id"]
    assert archivist.client.get(f"{API}/research-works/{work_id}/metadata").status_code == 404

    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")
    reviewed(dean, database, work_id, "APPROVE", 2)

    assert decide(archivist, title, "ACCEPT").status_code == 201


def test_supersession_follows_submission_and_keeps_decisions(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    supervisor: UUID,
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft, _ = submitted_work(app_factory, database, submission_store)
    assign_supervisor(app_factory, work_id, supervisor)
    first = candidates(owner, work_id)
    assert decide(owner, first[(1, "TITLE")]["id"], "ACCEPT").status_code == 201
    reviewed(
        Actor(app_factory(), "sam"),
        database,
        work_id,
        "REQUEST_SUPERVISOR_CORRECTIONS",
        2,
        REASON,
    )
    newer = pdf_text(REPORT.replace("Campus buildings", "Teaching buildings"))
    second_id = processed_version(owner, database, submission_store, draft, newer)

    # A newer version that isn't submitted supersedes nothing that was submitted.
    before = candidates(owner, work_id)
    assert before[(1, "ABSTRACT")]["status"] == "PENDING"
    assert before[(2, "ABSTRACT")]["can_decide"] is False
    assert submit(owner, draft, second_id, "SUBMIT_CORRECTIONS", 3).status_code == 201

    after = candidates(owner, work_id)
    for field in ("ABSTRACT", "KEYWORDS"):
        assert after[(1, field)]["status"] == "SUPERSEDED"
        assert after[(1, field)]["superseded_by"] == after[(2, field)]["id"]
    assert after[(1, "TITLE")]["status"] == "ACCEPTED"
    assert after[(2, "ABSTRACT")]["can_decide"] is True
    late = decide(owner, after[(1, "ABSTRACT")]["id"], "ACCEPT")
    assert late.status_code == 409
    assert error_without_request_id(late)["code"] == "metadata_candidate_superseded"
    view = metadata(owner, work_id)["submissions"][0]
    assert view["validated_document_title"]["revision"] == 1
    assert (
        decide(owner, after[(2, "TITLE")]["id"], "CORRECT", corrected_value="Heating").status_code
        == 201
    )
    view = metadata(owner, work_id)["submissions"][0]
    assert [item["revision"] for item in view["history"]] == [2, 1]
    assert view["validated_document_title"]["value"] == "Heating"


def test_a_retried_run_of_the_same_version_supersedes_its_earlier_candidates(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, _, version_id = submitted_work(app_factory, database, submission_store)
    first = candidates(owner, work_id)
    now = utc_now()
    retry_id = uuid4()
    with database.begin() as connection:
        initial = (
            connection.execute(
                text("SELECT * FROM document_processing_runs WHERE submission_version_id = :v"),
                {"v": version_id},
            )
            .mappings()
            .one()
        )
        connection.execute(
            text(
                "INSERT INTO document_processing_runs (id, submission_version_id,"
                " retry_of_run_id, requested_by, idempotency_key, status, source_sha256,"
                " configuration, configuration_sha256, warnings, failure_retryable,"
                " active_for_retrieval, queued_at) VALUES (:id, :v, :initial, :user, :key,"
                " 'PROCESSING', :sha, '{}', :csha, '[]', false, false, :now)"
            ),
            {
                "id": retry_id,
                "v": version_id,
                "initial": initial["id"],
                "user": people["researcher"],
                "key": uuid4().hex,
                "sha": initial["source_sha256"],
                "csha": initial["configuration_sha256"],
                "now": now,
            },
        )
        connection.execute(
            text(
                "INSERT INTO document_processing_texts (processing_run_id, normalized_text)"
                " VALUES (:id, :text)"
            ),
            {"id": retry_id, "text": "Title: Retried title\nKeywords: retry"},
        )
        connection.execute(
            text(
                "UPDATE document_processing_runs SET status = 'COMPLETE', text_sha256 = :sha,"
                " character_count = 10, chunk_count = 0, page_count = 1,"
                " active_for_retrieval = true, completed_at = :now WHERE id = :id"
            ),
            {"id": retry_id, "sha": "0" * 64, "now": now},
        )
        assert generate_candidates(connection, retry_id, now=now) == 3

    with database.connect() as connection:
        superseded = connection.execute(
            text("SELECT count(*) FROM metadata_candidate_supersessions")
        ).scalar_one()
        retried = connection.execute(
            select(metadata_candidates.c.extracted_value).where(
                metadata_candidates.c.processing_run_id == retry_id,
                metadata_candidates.c.field == "TITLE",
            )
        ).scalar_one()
    assert superseded == 3
    assert retried == "Retried title"
    after = metadata(owner, work_id)["submissions"][0]["candidates"]
    old_ids = {item["id"] for item in first.values()}
    assert {item["status"] for item in after if item["id"] in old_ids} == {"SUPERSEDED"}


def test_candidates_decisions_and_validated_values_are_protected_by_the_database(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, _, _ = submitted_work(app_factory, database, submission_store)
    found = candidates(owner, work_id)
    assert decide(owner, found[(1, "TITLE")]["id"], "ACCEPT").status_code == 201

    for statement in (
        "UPDATE metadata_candidates SET extracted_value = 'changed'",
        "DELETE FROM metadata_candidates",
        "UPDATE metadata_decisions SET rationale = 'A different rationale'",
        "DELETE FROM metadata_decisions",
        "UPDATE validated_submission_metadata SET value = 'changed'",
        "DELETE FROM validated_submission_metadata",
    ):
        with pytest.raises(DBAPIError), database.begin() as connection:
            connection.execute(text(statement))
    with pytest.raises(IntegrityError), database.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO metadata_decisions (id, candidate_id, decision, decided_by,"
                " decided_at, idempotency_key) VALUES (gen_random_uuid(), :c, 'REJECT', :u,"
                " now(), 'no-rationale')"
            ),
            {"c": found[(1, "ABSTRACT")]["id"], "u": people["researcher"]},
        )


def test_the_downgrade_refuses_to_discard_decisions(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", os.environ["TEST_DATABASE_URL"].replace("%", "%%"))
    command.downgrade(config, "20261004_0013")
    command.upgrade(config, "head")
    # The round trip drops the semesters (RM-105); the demo seed adds them back.
    with database.begin() as connection:
        seed_demo(connection, password=PASSWORD, now=utc_now())
    work_id, owner, _, _ = submitted_work(app_factory, database, submission_store)
    assert (
        decide(owner, candidates(owner, work_id)[(1, "TITLE")]["id"], "ACCEPT").status_code == 201
    )

    with pytest.raises(RuntimeError, match="metadata decisions would be lost"):
        command.downgrade(config, "20261004_0013")
    assert count(database, "metadata_decisions") == 1
