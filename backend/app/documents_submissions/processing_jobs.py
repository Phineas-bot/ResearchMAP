"""Durable worker handlers for clean SubmissionVersion processing."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, select, update
from sqlalchemy.exc import SQLAlchemyError

from app.documents_submissions.events import SUBMISSION_VERSION_CLEARED
from app.documents_submissions.processing import (
    CHUNKING_VERSION,
    PROCESS_DOCUMENT_JOB,
    fail_run,
    persist_artifacts,
    prepare_artifacts,
    processing_run_row,
    queue_initial_run,
)
from app.documents_submissions.processing_settings import ProcessingSettings
from app.documents_submissions.storage import SubmissionFileStore, file_sha256
from app.documents_submissions.tables import (
    document_processing_runs,
    submission_version_scans,
    submission_versions,
)
from app.identity.public import utc_now
from app.integrations.public import DocumentParser, DocumentParserFailure
from app.system.work import ClaimedJob, JobHandler, OutboxEvent, OutboxHandler


class ProcessingTemporarilyUnavailable(Exception):
    """Sanitized retry signal; the generic worker persists only this type name."""


def queue_cleared_version(
    connection: Connection,
    event: OutboxEvent,
    *,
    settings: ProcessingSettings,
) -> None:
    queue_initial_run(
        connection,
        UUID(str(event.payload["submission_version_id"])),
        correlation_id=event.correlation_id,
        now=utc_now(),
        max_attempts=settings.automatic_attempts,
    )


def process_version(
    store: SubmissionFileStore, parser: DocumentParser, settings: ProcessingSettings
) -> JobHandler:
    def handle(connection: Connection, job: ClaimedJob) -> None:
        run_id = UUID(str(job.payload["processing_run_id"]))
        run = processing_run_row(connection, run_id, lock=True)
        if run is None:
            # A controlled derived-data rollback may remove the run before an old job.
            return
        if run["status"] in {"COMPLETE", "PARTIAL", "FAILED"}:
            return
        source = (
            connection.execute(
                select(
                    submission_versions.c.id,
                    submission_versions.c.storage_id,
                    submission_versions.c.media_type,
                    submission_versions.c.sha256,
                    submission_version_scans.c.status.label("scan_status"),
                )
                .join(
                    submission_version_scans,
                    submission_version_scans.c.submission_version_id == submission_versions.c.id,
                )
                .where(submission_versions.c.id == run["submission_version_id"])
            )
            .mappings()
            .first()
        )
        now = utc_now()
        connection.execute(
            update(document_processing_runs)
            .where(document_processing_runs.c.id == run_id)
            .values(status="PROCESSING", started_at=run["started_at"] or now)
        )
        if source is None:
            fail_run(
                connection,
                run_id,
                code="source_missing",
                retryable=True,
                parser=parser,
                now=now,
            )
            return
        if source["scan_status"] != "CLEAN":
            fail_run(
                connection,
                run_id,
                code="source_not_clean",
                retryable=False,
                parser=parser,
                now=now,
            )
            return
        path = store.path(source["storage_id"], "clean")
        if not path.is_file():
            _retry_or_fail(connection, run_id, job, parser, "source_missing", now)
            return
        if source["sha256"] != run["source_sha256"] or file_sha256(path) != source["sha256"]:
            fail_run(
                connection,
                run_id,
                code="source_checksum_mismatch",
                retryable=False,
                parser=parser,
                now=now,
            )
            return
        try:
            extracted = parser.extract(source["storage_id"], source["media_type"], str(run_id))
        except DocumentParserFailure as error:
            if error.retryable:
                _retry_or_fail(connection, run_id, job, parser, error.code, now)
            else:
                fail_run(
                    connection,
                    run_id,
                    code=error.code,
                    retryable=False,
                    parser=parser,
                    now=now,
                )
            return
        except Exception:
            _retry_or_fail(connection, run_id, job, parser, "parser_unavailable", now)
            return
        if extracted.kind == "pdf" and len(extracted.pages) > settings.max_pages:
            fail_run(
                connection,
                run_id,
                code="page_limit_exceeded",
                retryable=False,
                parser=parser,
                now=now,
            )
            return
        try:
            artifacts = prepare_artifacts(extracted, chunk_characters=settings.chunk_characters)
        except (TypeError, ValueError):
            fail_run(
                connection,
                run_id,
                code="invalid_parser_output",
                retryable=False,
                parser=parser,
                now=now,
            )
            return
        if len(artifacts.normalized_text) > settings.max_text_characters:
            fail_run(
                connection,
                run_id,
                code="text_limit_exceeded",
                retryable=False,
                parser=parser,
                now=now,
            )
            return
        try:
            with connection.begin_nested():
                persist_artifacts(
                    connection,
                    run_id=run_id,
                    version_id=source["id"],
                    parser=parser,
                    artifacts=artifacts,
                    chunking_version=CHUNKING_VERSION,
                    now=now,
                )
        except SQLAlchemyError:
            _retry_or_fail(connection, run_id, job, parser, "projection_unavailable", now)

    return handle


def _retry_or_fail(
    connection: Connection,
    run_id: UUID,
    job: ClaimedJob,
    parser: DocumentParser,
    code: str,
    now: datetime,
) -> None:
    if job.attempts < job.max_attempts:
        raise ProcessingTemporarilyUnavailable
    fail_run(
        connection,
        run_id,
        code=code,
        retryable=True,
        parser=parser,
        now=now,
    )


def processing_outbox_handlers(
    settings: ProcessingSettings | None = None,
) -> dict[str, OutboxHandler]:
    configured = settings or ProcessingSettings()
    return {
        SUBMISSION_VERSION_CLEARED: lambda connection, event: queue_cleared_version(
            connection, event, settings=configured
        )
    }


def processing_job_handlers(
    store: SubmissionFileStore,
    parser: DocumentParser,
    settings: ProcessingSettings | None = None,
) -> dict[str, JobHandler]:
    configured = settings or ProcessingSettings()
    return {PROCESS_DOCUMENT_JOB: process_version(store, parser, configured)}


__all__ = ["processing_job_handlers", "processing_outbox_handlers"]
