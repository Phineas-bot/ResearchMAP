"""Worker handler that scans staged import files (RM-082)."""

from uuid import UUID

from sqlalchemy import Connection

from app.documents_submissions.public import SubmissionFileStore
from app.identity.public import utc_now
from app.imports.service import SCAN_JOB, scan_staged_file
from app.integrations.public import MalwareScanner
from app.system.work import ClaimedJob, JobHandler


def import_job_handlers(
    staging: SubmissionFileStore, scanner: MalwareScanner
) -> dict[str, JobHandler]:
    def scan(connection: Connection, job: ClaimedJob) -> None:
        scan_staged_file(
            connection,
            staging,
            scanner,
            UUID(str(job.payload["import_record_id"])),
            str(job.payload["storage_id"]),
            now=utc_now(),
        )

    return {SCAN_JOB: scan}


__all__ = ["import_job_handlers"]
