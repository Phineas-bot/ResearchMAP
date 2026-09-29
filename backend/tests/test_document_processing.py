"""Traceable processing of clean immutable submission versions (RM-032)."""

from collections.abc import Mapping
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, body, error_without_request_id
from conftest import AppFactory
from research_support import Actor, approved_work, moved
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from submission_support import open_submission, pdf_bytes, scan, submit, uploaded

from app.documents_submissions import processing as processing_module
from app.documents_submissions.events import SUBMISSION_VERSION_CLEARED
from app.documents_submissions.processing_jobs import (
    processing_job_handlers,
    processing_outbox_handlers,
)
from app.documents_submissions.storage import SubmissionFileStore
from app.identity.public import utc_now
from app.integrations.documents import ExtractedDocument, ExtractedPage
from app.system.work import OutboxMessage, append_outbox_event, relay_outbox, run_next_job

pytestmark = pytest.mark.postgres


class StubDocumentParser:
    name = "stub-parser"
    version = "1.0"
    configuration: Mapping[str, object] = {"normalization": "researchmap-text-v1"}

    def __init__(self, result: ExtractedDocument) -> None:
        self.result = result
        self.calls: list[tuple[str, str, str]] = []

    def extract(self, storage_id: str, media_type: str, request_id: str) -> ExtractedDocument:
        self.calls.append((storage_id, media_type, request_id))
        return self.result


class ExplodingParser:
    name = "exploding-parser"
    version = "1.0"
    configuration: Mapping[str, object] = {"normalization": "researchmap-text-v1"}

    def extract(self, storage_id: str, media_type: str, request_id: str) -> ExtractedDocument:
        raise RuntimeError("C:\\private\\source.pdf contained SECRET EXTRACTED TEXT")


def _queue_requirements(database: Engine) -> None:
    # The ResearchWork-created event materializes its governed submissions.
    from app.documents_submissions.jobs import submission_outbox_handlers

    assert relay_outbox(database, submission_outbox_handlers(), batch_size=200) >= 1


def _clean_version(
    app_factory: AppFactory,
    database: Engine,
    submission_store: SubmissionFileStore,
    *,
    content: bytes | None = None,
) -> tuple[Actor, str, dict[str, Any]]:
    work_id = approved_work(app_factory)
    _queue_requirements(database)
    owner = Actor(app_factory(), "researcher")
    moved(owner, work_id, "START_DRAFT_SUBMISSION", 0)
    submission_id = open_submission(owner, work_id)
    version = uploaded(owner, submission_id, content or pdf_bytes("Processing test"))
    assert scan(database, submission_store) == ["succeeded"]
    return owner, work_id, version


def test_cleared_pdf_completes_with_page_bounded_chunks_and_provenance(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    owner, _work_id, version = _clean_version(
        app_factory,
        database,
        submission_store,
        content=pdf_bytes("Introduction\\nCampus energy use\\nReferences\\n[1] Source"),
    )

    parser = StubDocumentParser(
        ExtractedDocument(
            kind="pdf",
            pages=(
                ExtractedPage(1, "Introduction\nCampus energy use"),
                ExtractedPage(2, "References\n[1] Source"),
            ),
            text=None,
            warnings=(),
        )
    )
    # SUBMISSION_VERSION_CLEARED is the only initial trigger, and a duplicate event
    # converges on the same initial run.
    with database.begin() as connection:
        append_outbox_event(
            connection,
            OutboxMessage(
                event_type=SUBMISSION_VERSION_CLEARED,
                aggregate_type="submission_version",
                aggregate_id=UUID(version["id"]),
                actor="system:test-duplicate",
                correlation_id=uuid4(),
                payload={"submission_version_id": version["id"]},
            ),
            now=utc_now(),
        )
    assert relay_outbox(database, processing_outbox_handlers(), batch_size=200) == 2

    queued = owner.client.get(f"{API}/submission-versions/{version['id']}/processing")
    assert queued.status_code == 200, queued.text
    assert body(queued)["current"]["status"] == "QUEUED"

    outcome = run_next_job(
        database,
        processing_job_handlers(submission_store, parser),
        worker_id="processing-test",
        lease_seconds=60,
    )
    assert outcome == "succeeded"

    completed = owner.client.get(f"{API}/submission-versions/{version['id']}/processing")
    assert completed.status_code == 200, completed.text
    current = body(completed)["current"]
    assert current["status"] == "COMPLETE"
    assert current["retry_of_run_id"] is None
    assert current["source_sha256"] == version["sha256"]
    assert current["processor"] == {
        "name": "stub-parser",
        "version": "1.0",
        "configuration": {
            "normalization": "researchmap-text-v1",
            "chunking": "fixed-character-v1",
        },
    }
    assert current["artifacts"] == {
        "text_sha256": current["artifacts"]["text_sha256"],
        "page_count": 2,
        "character_count": 54,
        "section_count": 2,
        "reference_count": 1,
        "chunk_count": 2,
        "active_for_retrieval": True,
    }
    assert current["can_retry"] is False

    with database.connect() as connection:
        chunks = (
            connection.execute(
                text(
                    "SELECT page_number, start_offset, end_offset, text_sha256, "
                    "active_for_retrieval FROM document_chunks ORDER BY ordinal"
                )
            )
            .mappings()
            .all()
        )
        run_count = connection.execute(
            text(
                "SELECT count(*) FROM document_processing_runs "
                "WHERE submission_version_id = :version"
            ),
            {"version": version["id"]},
        ).scalar_one()
    assert [(row["page_number"], row["start_offset"], row["end_offset"]) for row in chunks] == [
        (1, 0, 30),
        (2, 0, 21),
    ]
    assert all(row["active_for_retrieval"] for row in chunks)
    assert all(len(row["text_sha256"]) == 64 for row in chunks)
    assert run_count == 1
    assert len(parser.calls) == 1

    artifacts = owner.client.get(f"{API}/processing-runs/{current['id']}/artifacts")
    assert artifacts.status_code == 200, artifacts.text
    evidence = body(artifacts)
    assert evidence["normalized_text"] == (
        "Introduction\nCampus energy use\n\f\nReferences\n[1] Source"
    )
    assert [item["validation_state"] for item in evidence["sections"]] == [
        "UNVERIFIED",
        "UNVERIFIED",
    ]
    assert evidence["references"][0]["text"] == "[1] Source"

    with (
        pytest.raises(DBAPIError, match="terminal document processing runs are immutable"),
        database.begin() as connection,
    ):
        connection.execute(
            text("UPDATE document_processing_runs SET warnings = '[]' WHERE id = :run"),
            {"run": current["id"]},
        )
    with (
        pytest.raises(DBAPIError, match="terminal document processing artifacts are immutable"),
        database.begin() as connection,
    ):
        connection.execute(
            text("UPDATE document_chunks SET text = 'changed' WHERE processing_run_id = :run"),
            {"run": current["id"]},
        )
    with (
        pytest.raises(DBAPIError, match="terminal document processing artifacts are immutable"),
        database.begin() as connection,
    ):
        connection.execute(
            text(
                "INSERT INTO extracted_sections "
                "(processing_run_id, ordinal, title, page_number, start_offset, end_offset, "
                "validation_state) VALUES (:run, 999, 'Late artifact', 1, 0, 4, 'UNVERIFIED')"
            ),
            {"run": current["id"]},
        )


def test_worker_rechecks_checksum_before_parsing(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    owner, _work_id, version = _clean_version(app_factory, database, submission_store)
    parser = StubDocumentParser(
        ExtractedDocument(
            kind="pdf",
            pages=(ExtractedPage(1, "Safe text"),),
            text=None,
            warnings=(),
        )
    )
    assert relay_outbox(database, processing_outbox_handlers(), batch_size=200) == 1
    with database.connect() as connection:
        storage_id = connection.execute(
            text("SELECT storage_id FROM submission_versions WHERE id = :version"),
            {"version": version["id"]},
        ).scalar_one()
    submission_store.path(storage_id, "clean").write_bytes(b"tampered")
    assert (
        run_next_job(
            database,
            processing_job_handlers(submission_store, parser),
            worker_id="processing-test",
            lease_seconds=60,
        )
        == "succeeded"
    )
    current = body(owner.client.get(f"{API}/submission-versions/{version['id']}/processing"))[
        "current"
    ]
    assert current["status"] == "FAILED"
    assert current["started_at"] is not None
    assert current["failure"] == {
        "code": "source_checksum_mismatch",
        "message": "The source failed its integrity check.",
        "retryable": False,
    }
    assert parser.calls == []
    refused = owner.client.post(
        f"{API}/processing-runs/{current['id']}/retries",
        headers={
            "X-CSRF-Token": owner.me["csrf_token"],
            "Idempotency-Key": "retry-permanent-1",
        },
    )
    assert refused.status_code == 409, refused.text
    assert error_without_request_id(refused)["code"] == "run_not_retryable"


def test_transient_parser_failure_is_sanitized_and_automatically_retried(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    owner, _work_id, version = _clean_version(app_factory, database, submission_store)
    parser = ExplodingParser()
    assert relay_outbox(database, processing_outbox_handlers(), batch_size=200) == 1
    clock = utc_now() + timedelta(minutes=1)
    outcomes = [
        run_next_job(
            database,
            processing_job_handlers(submission_store, parser),
            worker_id="processing-test",
            lease_seconds=60,
            now=lambda offset=offset: clock + timedelta(minutes=offset),
        )
        for offset in range(3)
    ]
    assert outcomes == ["queued", "queued", "succeeded"]
    current = body(owner.client.get(f"{API}/submission-versions/{version['id']}/processing"))[
        "current"
    ]
    assert current["status"] == "FAILED"
    assert current["failure"] == {
        "code": "parser_unavailable",
        "message": "The document processor is temporarily unavailable.",
        "retryable": True,
    }
    serialized = str(current)
    assert "private" not in serialized
    assert "SECRET" not in serialized
    with database.connect() as connection:
        last_error = connection.execute(
            text(
                "SELECT last_error FROM background_jobs "
                "WHERE kind = 'documents_submissions.process_document'"
            )
        ).scalar_one()
    assert last_error is None or last_error == "ProcessingTemporarilyUnavailable"


def test_chunk_projection_failure_rolls_back_artifacts_and_recovers(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, _work_id, version = _clean_version(app_factory, database, submission_store)
    parser = StubDocumentParser(
        ExtractedDocument(
            kind="pdf",
            pages=(ExtractedPage(1, "Recoverable text"),),
            text=None,
            warnings=(),
        )
    )
    assert relay_outbox(database, processing_outbox_handlers(), batch_size=200) == 1
    original = processing_module.project_document_chunks

    def unavailable(*args: object, **kwargs: object) -> None:
        raise SQLAlchemyError("projection unavailable")

    monkeypatch.setattr(processing_module, "project_document_chunks", unavailable)
    clock = utc_now() + timedelta(minutes=1)
    assert (
        run_next_job(
            database,
            processing_job_handlers(submission_store, parser),
            worker_id="processing-test",
            lease_seconds=60,
            now=lambda: clock,
        )
        == "queued"
    )
    with database.connect() as connection:
        counts = connection.execute(
            text(
                "SELECT "
                "(SELECT count(*) FROM document_processing_texts), "
                "(SELECT count(*) FROM document_chunks)"
            )
        ).one()
    assert counts == (0, 0)

    monkeypatch.setattr(processing_module, "project_document_chunks", original)
    assert (
        run_next_job(
            database,
            processing_job_handlers(submission_store, parser),
            worker_id="processing-test",
            lease_seconds=60,
            now=lambda: clock + timedelta(minutes=1),
        )
        == "succeeded"
    )
    current = body(owner.client.get(f"{API}/submission-versions/{version['id']}/processing"))[
        "current"
    ]
    assert current["status"] == "COMPLETE"
    assert current["artifacts"]["active_for_retrieval"] is True


def test_partial_run_stays_inactive_and_retry_is_new_idempotent_run(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    owner, _work_id, version = _clean_version(app_factory, database, submission_store)
    parser = StubDocumentParser(
        ExtractedDocument(
            kind="docx",
            pages=(),
            text="Introduction\nRésumé 🔬\nReferences\n[1] Source",
            warnings=("layout_incomplete",),
        )
    )
    assert relay_outbox(database, processing_outbox_handlers(), batch_size=200) == 1
    assert (
        run_next_job(
            database,
            processing_job_handlers(submission_store, parser),
            worker_id="processing-test",
            lease_seconds=60,
        )
        == "succeeded"
    )
    current = body(owner.client.get(f"{API}/submission-versions/{version['id']}/processing"))[
        "current"
    ]
    assert current["status"] == "PARTIAL"
    assert current["artifacts"]["active_for_retrieval"] is False
    assert current["can_retry"] is True
    with database.connect() as connection:
        chunk = (
            connection.execute(
                text(
                    "SELECT source_kind, page_number, start_offset, end_offset, "
                    "active_for_retrieval FROM document_chunks"
                )
            )
            .mappings()
            .one()
        )
    assert dict(chunk) == {
        "source_kind": "docx_character",
        "page_number": None,
        "start_offset": 0,
        "end_offset": 43,
        "active_for_retrieval": False,
    }

    headers = {"X-CSRF-Token": owner.me["csrf_token"], "Idempotency-Key": "retry-partial-1"}
    retried = owner.client.post(f"{API}/processing-runs/{current['id']}/retries", headers=headers)
    assert retried.status_code == 201, retried.text
    retry = body(retried)
    assert retry["id"] != current["id"]
    assert retry["retry_of_run_id"] == current["id"]
    assert retry["status"] == "RETRYING"
    replay = owner.client.post(f"{API}/processing-runs/{current['id']}/retries", headers=headers)
    assert replay.status_code == 200, replay.text
    assert body(replay)["id"] == retry["id"]

    # Once the exact version is submitted, authorized staff may inspect but remain read-only.
    submitted = submit(owner, version["submission_id"], version["id"], "SUBMIT_DRAFT", 1)
    assert submitted.status_code == 201, submitted.text
    staff = Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")
    visible = staff.client.get(f"{API}/submission-versions/{version['id']}/processing")
    assert visible.status_code == 200, visible.text
    refused = staff.client.post(
        f"{API}/processing-runs/{current['id']}/retries",
        headers={"X-CSRF-Token": staff.me["csrf_token"], "Idempotency-Key": "staff-retry-1"},
    )
    assert refused.status_code == 403, refused.text
    assert error_without_request_id(refused) == {
        "code": "retry_not_permitted",
        "message": "Only active researchers taking part in this work can retry processing.",
        "details": {},
    }
