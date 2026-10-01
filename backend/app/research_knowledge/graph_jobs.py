"""Durable handlers for the verified Neo4j projection."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, select, update

from app.documents_submissions.events import RESEARCH_OUTPUT_CREATED
from app.governance_audit.public import record_audit
from app.identity.public import utc_now
from app.research_knowledge.graph_adapter import GraphAdapterUnavailable, GraphProjector
from app.research_knowledge.graph_projection import authoritative_snapshot
from app.research_knowledge.graph_state import GRAPH_PROJECTION_JOB, queue_graph_projection
from app.research_knowledge.tables import graph_projection_states
from app.research_lifecycle.events import (
    ASSIGNMENT_ENDED,
    EXAMINER_ASSIGNED,
    PARTICIPANT_ADDED,
    PARTICIPANT_ENDED,
    RESEARCH_WORK_CREATED,
    SUPERVISOR_ASSIGNED,
    WORKFLOW_TRANSITIONED,
)
from app.system.work import ClaimedJob, JobHandler, OutboxEvent, OutboxHandler


class GraphProjectionTemporarilyUnavailable(Exception):
    """Safe retry signal; provider details are deliberately discarded."""


def _queue_work(connection: Connection, event: OutboxEvent) -> None:
    queue_graph_projection(
        connection,
        UUID(str(event.payload["research_work_id"])),
        correlation_id=event.correlation_id,
        now=utc_now(),
    )


def _finish(
    connection: Connection,
    work_id: UUID,
    *,
    status: str,
    attempts: int,
    projected_digest: str | None,
    failure_code: str | None,
    now: datetime,
) -> None:
    connection.execute(
        update(graph_projection_states)
        .where(graph_projection_states.c.research_work_id == work_id)
        .values(
            status=status,
            attempts=attempts,
            projected_digest=projected_digest,
            failure_code=failure_code,
            completed_at=now,
        )
    )
    record_audit(
        connection,
        action=f"knowledge_graph.projection_{status.lower()}",
        resource_type="research_work",
        resource_id=work_id,
        actor_user_id=None,
        actor_role="worker",
        occurred_at=now,
        details={"reason_code": failure_code} if failure_code else {},
    )


def project_verified_graph(connection: Connection, job: ClaimedJob, graph: GraphProjector) -> None:
    work_id = UUID(str(job.payload["research_work_id"]))
    expected_digest = str(job.payload["desired_digest"])
    state = (
        connection.execute(
            select(graph_projection_states)
            .where(graph_projection_states.c.research_work_id == work_id)
            .with_for_update()
        )
        .mappings()
        .first()
    )
    if (
        state is None
        or state["desired_digest"] != expected_digest
        or (state["status"] == "SYNCED" and state["projected_digest"] == expected_digest)
    ):
        return
    now = utc_now()
    connection.execute(
        update(graph_projection_states)
        .where(graph_projection_states.c.research_work_id == work_id)
        .values(status="PROCESSING", attempts=job.attempts, failure_code=None, completed_at=None)
    )
    snapshot = authoritative_snapshot(connection, work_id)
    if snapshot is None:
        _finish(
            connection,
            work_id,
            status="FAILED",
            attempts=job.attempts,
            projected_digest=state["projected_digest"],
            failure_code="source_unavailable",
            now=now,
        )
        return
    if snapshot.digest != expected_digest:
        queue_graph_projection(
            connection,
            work_id,
            correlation_id=job.correlation_id,
            now=now,
        )
        return
    try:
        graph.project(snapshot)
    except GraphAdapterUnavailable as error:
        if job.attempts < job.max_attempts:
            raise GraphProjectionTemporarilyUnavailable from error
        _finish(
            connection,
            work_id,
            status="FAILED",
            attempts=job.attempts,
            projected_digest=state["projected_digest"],
            failure_code="graph_unavailable",
            now=now,
        )
        return
    _finish(
        connection,
        work_id,
        status="SYNCED",
        attempts=job.attempts,
        projected_digest=snapshot.digest,
        failure_code=None,
        now=now,
    )


def graph_outbox_handlers() -> dict[str, OutboxHandler]:
    return {
        event_type: _queue_work
        for event_type in (
            RESEARCH_WORK_CREATED,
            WORKFLOW_TRANSITIONED,
            SUPERVISOR_ASSIGNED,
            EXAMINER_ASSIGNED,
            ASSIGNMENT_ENDED,
            PARTICIPANT_ADDED,
            PARTICIPANT_ENDED,
            RESEARCH_OUTPUT_CREATED,
        )
    }


def graph_job_handlers(graph: GraphProjector) -> dict[str, JobHandler]:
    return {
        GRAPH_PROJECTION_JOB: lambda connection, job: project_verified_graph(connection, job, graph)
    }


__all__ = ["graph_job_handlers", "graph_outbox_handlers"]
