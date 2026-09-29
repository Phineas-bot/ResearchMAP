"""Worker handlers: a new ResearchWork gets the submissions its pinned template requires."""

from uuid import UUID

from sqlalchemy import Connection

from app.documents_submissions.requirements import materialize
from app.identity.public import utc_now
from app.research_lifecycle.events import RESEARCH_WORK_CREATED
from app.system.work import OutboxEvent, OutboxHandler


def create_requirements(connection: Connection, event: OutboxEvent) -> None:
    """Idempotent: a redelivered event finds the submissions already there.

    A failure raises, so the outbox relay records the error and retries with backoff.
    """
    materialize(connection, UUID(str(event.payload["research_work_id"])), now=utc_now())


def submission_outbox_handlers() -> dict[str, OutboxHandler]:
    return {RESEARCH_WORK_CREATED: create_requirements}
