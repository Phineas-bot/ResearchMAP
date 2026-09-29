"""Worker handlers for submissions.

- A new ResearchWork gets the submissions its pinned template requires (RM-030).
- Every uploaded version is scanned for malware before anyone can download, submit or
  process it (RM-031, issue #23). A clean file moves out of quarantine; an infected one
  stays there, unavailable. When the scanner can't give a verdict the job retries with
  backoff and the version stays pending.
"""

import logging
from uuid import UUID

from sqlalchemy import Connection, select, update

from app.documents_submissions.events import (
    DOCUMENT_PROCESSING_COMPLETED,
    SUBMISSION_VERSION_UPLOADED,
    submission_version_scanned,
)
from app.documents_submissions.metadata import generate_candidates
from app.documents_submissions.requirements import materialize
from app.documents_submissions.settings import SubmissionSettings
from app.documents_submissions.storage import SubmissionFileStore, file_sha256
from app.documents_submissions.tables import (
    submission_version_scans,
    submission_versions,
    submissions,
)
from app.documents_submissions.versions import SCAN_JOB, SCAN_MAX_ATTEMPTS, scan_job_key
from app.governance_audit.public import record_audit
from app.identity.public import utc_now
from app.integrations.public import ClamdScanner, FakeScanner, MalwareScanner
from app.research_lifecycle.events import RESEARCH_WORK_CREATED
from app.system.work import (
    ClaimedJob,
    JobHandler,
    NonRetryableJobError,
    OutboxEvent,
    OutboxHandler,
    append_outbox_event,
    enqueue_job,
)

LOGGER = logging.getLogger(__name__)


def create_requirements(connection: Connection, event: OutboxEvent) -> None:
    """Idempotent: a redelivered event finds the submissions already there.

    A failure raises, so the outbox relay records the error and retries with backoff.
    """
    materialize(connection, UUID(str(event.payload["research_work_id"])), now=utc_now())


def queue_scan(connection: Connection, event: OutboxEvent) -> None:
    """One scan job per version: a redelivered event finds it already queued."""
    version_id = UUID(str(event.payload["submission_version_id"]))
    enqueue_job(
        connection,
        kind=SCAN_JOB,
        payload={"submission_version_id": str(version_id)},
        idempotency_key=scan_job_key(version_id),
        correlation_id=event.correlation_id,
        now=utc_now(),
        max_attempts=SCAN_MAX_ATTEMPTS,
    )


def scan_version(store: SubmissionFileStore, scanner: MalwareScanner) -> JobHandler:
    def handle(connection: Connection, job: ClaimedJob) -> None:
        version_id = UUID(str(job.payload["submission_version_id"]))
        row = (
            connection.execute(
                select(
                    submission_versions,
                    submissions.c.research_work_id,
                    submission_version_scans.c.status,
                )
                .join(submissions, submissions.c.id == submission_versions.c.submission_id)
                .join(
                    submission_version_scans,
                    submission_version_scans.c.submission_version_id == submission_versions.c.id,
                )
                .where(submission_versions.c.id == version_id)
                .with_for_update(of=submission_version_scans)
            )
            .mappings()
            .first()
        )
        if row is None:
            raise NonRetryableJobError("the submission version does not exist")
        if row["status"] != "PENDING_SCAN":
            return
        path = store.locate(row["storage_id"])
        if path is None:
            raise NonRetryableJobError("the stored file is missing")
        if file_sha256(path) != row["sha256"]:
            raise NonRetryableJobError("the stored file does not match its checksum")
        # ScannerUnavailable propagates: the job retries and the version stays pending.
        verdict = scanner.scan(path)
        clean = verdict.outcome == "clean"
        if clean:
            # Moved before the result commits, so CLEAN always means the file is served
            # from the clean area. A retry after a failed commit finds it there.
            store.promote(row["storage_id"])
        now = utc_now()
        connection.execute(
            update(submission_version_scans)
            .where(submission_version_scans.c.submission_version_id == version_id)
            .values(
                status="CLEAN" if clean else "INFECTED",
                scanner=scanner.name,
                scanner_version=verdict.scanner_version[:200],
                finding=verdict.finding,
                scanned_at=now,
            )
        )
        record_audit(
            connection,
            action="submission_version.scanned",
            resource_type="submission_version",
            resource_id=version_id,
            actor_user_id=None,
            actor_role=None,
            occurred_at=now,
            details={
                "research_work_id": str(row["research_work_id"]),
                "submission_id": str(row["submission_id"]),
                "version_number": row["version_number"],
                "result": "clean" if clean else "infected",
                "scanner": scanner.name,
                "scanner_version": verdict.scanner_version[:200],
            }
            | ({} if verdict.finding is None else {"finding": verdict.finding}),
        )
        append_outbox_event(
            connection,
            submission_version_scanned(
                clean=clean,
                version_id=version_id,
                submission_id=row["submission_id"],
                research_work_id=row["research_work_id"],
                version_number=row["version_number"],
                scanned_at=now,
                correlation_id=job.correlation_id,
            ),
            now=now,
        )
        if not clean:
            LOGGER.warning(
                "submission version quarantined",
                extra={"submission_version_id": str(version_id)},
            )

    return handle


def scanner_for(settings: SubmissionSettings) -> MalwareScanner:
    """ClamAV everywhere except the test environment, which settings already enforce."""
    if settings.scanner == "fake":
        return FakeScanner()
    return ClamdScanner(
        settings.clamd_host, settings.clamd_port, timeout_seconds=settings.scan_timeout_seconds
    )


def create_metadata_candidates(connection: Connection, event: OutboxEvent) -> None:
    """Idempotent: one candidate per run and field, so a redelivered event adds nothing."""
    generate_candidates(connection, UUID(str(event.payload["processing_run_id"])), now=utc_now())


def submission_outbox_handlers() -> dict[str, OutboxHandler]:
    return {
        RESEARCH_WORK_CREATED: create_requirements,
        SUBMISSION_VERSION_UPLOADED: queue_scan,
        DOCUMENT_PROCESSING_COMPLETED: create_metadata_candidates,
    }


def submission_job_handlers(
    store: SubmissionFileStore, scanner: MalwareScanner
) -> dict[str, JobHandler]:
    return {SCAN_JOB: scan_version(store, scanner)}
