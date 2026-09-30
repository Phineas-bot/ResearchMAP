"""Durable projection handlers for authorized hybrid research search."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, select, update

from app.documents_submissions.events import (
    DOCUMENT_PROCESSING_COMPLETED,
    SUBMISSION_METADATA_DECIDED,
    SUBMISSION_VERSION_SUBMITTED,
)
from app.documents_submissions.public import search_sources_for_submission
from app.governance_audit.public import record_audit
from app.identity.public import utc_now
from app.intelligence.embeddings import EmbedderProvider, ModelUnavailableError
from app.research_knowledge.search import (
    SEARCH_JOB,
    index_version,
    prepare_search_source,
    projection_values,
    queue_search_projection,
    upsert_projection,
)
from app.research_knowledge.tables import research_search_states
from app.system.work import ClaimedJob, JobHandler, OutboxEvent, OutboxHandler


class SearchProjectionTemporarilyUnavailable(Exception):
    pass


def _queue_version(connection: Connection, event: OutboxEvent) -> None:
    queue_search_projection(
        connection,
        UUID(str(event.payload["submission_version_id"])),
        correlation_id=event.correlation_id,
        now=utc_now(),
    )


def _queue_metadata_source(connection: Connection, event: OutboxEvent) -> None:
    for source in search_sources_for_submission(
        connection, UUID(str(event.payload["submission_id"]))
    ):
        queue_search_projection(
            connection,
            source.submission_version_id,
            correlation_id=event.correlation_id,
            now=utc_now(),
        )


def _finish(
    connection: Connection,
    version_id: UUID,
    *,
    status: str,
    failure_code: str | None,
    now: datetime,
) -> None:
    connection.execute(
        update(research_search_states)
        .where(research_search_states.c.submission_version_id == version_id)
        .values(status=status, failure_code=failure_code, completed_at=now)
    )
    record_audit(
        connection,
        action=f"research_search.index_{status.lower()}",
        resource_type="submission_version",
        resource_id=version_id,
        actor_user_id=None,
        actor_role="worker",
        occurred_at=now,
        details={"reason_code": failure_code} if failure_code else {},
    )


def project_search_document(
    connection: Connection, job: ClaimedJob, embedders: EmbedderProvider
) -> None:
    version_id = UUID(str(job.payload["submission_version_id"]))
    expected_digest = str(job.payload["source_digest"])
    state = (
        connection.execute(
            select(research_search_states)
            .where(research_search_states.c.submission_version_id == version_id)
            .with_for_update()
        )
        .mappings()
        .first()
    )
    if state is None or state["source_digest"] != expected_digest or state["status"] == "READY":
        return
    now = utc_now()
    connection.execute(
        update(research_search_states)
        .where(research_search_states.c.submission_version_id == version_id)
        .values(status="PROCESSING", failure_code=None, completed_at=None)
    )
    prepared = prepare_search_source(connection, version_id)
    if prepared is None:
        _finish(
            connection,
            version_id,
            status="FAILED",
            failure_code="index_unavailable",
            now=now,
        )
        return
    if prepared.digest != expected_digest:
        queue_search_projection(
            connection,
            version_id,
            correlation_id=job.correlation_id,
            now=now,
        )
        return
    text = "\n".join(
        [
            prepared.source.title,
            prepared.source.abstract,
            *prepared.source.keywords,
            prepared.permitted_text,
        ]
    )
    try:
        embedder = embedders.get()
        embedding = embedder.embed([text])[0]
        index_id = index_version(connection, embedder, now=now)
    except ModelUnavailableError:
        upsert_projection(
            connection,
            projection_values(prepared, now=now, index_version_id=None, embedding=None),
        )
        _finish(
            connection,
            version_id,
            status="FAILED",
            failure_code="model_unavailable",
            now=now,
        )
        return
    except Exception as error:
        if job.attempts < job.max_attempts:
            raise SearchProjectionTemporarilyUnavailable from error
        upsert_projection(
            connection,
            projection_values(prepared, now=now, index_version_id=None, embedding=None),
        )
        _finish(
            connection,
            version_id,
            status="FAILED",
            failure_code="index_unavailable",
            now=now,
        )
        return
    upsert_projection(
        connection,
        projection_values(prepared, now=now, index_version_id=index_id, embedding=embedding),
    )
    _finish(connection, version_id, status="READY", failure_code=None, now=now)


def search_outbox_handlers() -> dict[str, OutboxHandler]:
    return {
        DOCUMENT_PROCESSING_COMPLETED: _queue_version,
        SUBMISSION_VERSION_SUBMITTED: _queue_version,
        SUBMISSION_METADATA_DECIDED: _queue_metadata_source,
    }


def search_job_handlers(embedders: EmbedderProvider) -> dict[str, JobHandler]:
    return {SEARCH_JOB: lambda connection, job: project_search_document(connection, job, embedders)}


__all__ = ["search_job_handlers", "search_outbox_handlers"]
