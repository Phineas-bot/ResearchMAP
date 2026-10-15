"""Worker handlers for related-work checks."""

from uuid import UUID

from sqlalchemy import Connection

from app.integrations.public import ScholarlyLiteratureProvider
from app.intelligence.embeddings import EmbedderProvider, ModelUnavailableError
from app.research_knowledge.checks import RUN_CHECK_JOB, queue_submission_check, run_check
from app.research_knowledge.literature import RUN_LITERATURE_JOB, run_search
from app.research_lifecycle.events import PROPOSAL_SUBMITTED
from app.system.work import (
    ClaimedJob,
    JobHandler,
    NonRetryableJobError,
    OutboxHandler,
    utc_now,
)


def knowledge_outbox_handlers() -> dict[str, OutboxHandler]:
    return {PROPOSAL_SUBMITTED: queue_submission_check}


def knowledge_job_handlers(embedders: EmbedderProvider) -> dict[str, JobHandler]:
    def run(connection: Connection, job: ClaimedJob) -> None:
        try:
            embedder = embedders.get()
        except ModelUnavailableError as error:
            # Retrying cannot bring back a model missing from the image; fail visibly.
            raise NonRetryableJobError(f"model_unavailable: {error}") from error
        run_check(connection, UUID(str(job.payload["analysis_id"])), embedder)

    return {RUN_CHECK_JOB: run}


def literature_job_handlers(
    provider: ScholarlyLiteratureProvider | None,
) -> dict[str, JobHandler]:
    """RM-115: one call to the published-literature provider per queued search."""

    def run(connection: Connection, job: ClaimedJob) -> None:
        run_search(connection, UUID(str(job.payload["search_id"])), provider, now=utc_now())

    return {RUN_LITERATURE_JOB: run}
