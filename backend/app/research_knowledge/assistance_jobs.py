"""Worker handler that completes queued AI assistance reports (RM-081)."""

from uuid import UUID

from sqlalchemy import Connection

from app.identity.public import utc_now
from app.integrations.public import AIGateway
from app.research_knowledge.assistance import ASSISTANCE_JOB, run_assistance
from app.system.work import ClaimedJob, JobHandler


def assistance_job_handlers(gateway: AIGateway) -> dict[str, JobHandler]:
    def complete(connection: Connection, job: ClaimedJob) -> None:
        report_id = UUID(str(job.payload["ai_assistance_report_id"]))
        run_assistance(connection, gateway, report_id, now=utc_now())

    return {ASSISTANCE_JOB: complete}


__all__ = ["assistance_job_handlers"]
