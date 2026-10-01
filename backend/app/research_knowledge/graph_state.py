"""PostgreSQL-owned queue and checkpoint state for RM-051 graph projection."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, select, update

from app.research_knowledge.graph_projection import authoritative_snapshot
from app.research_knowledge.tables import graph_projection_states
from app.system.work import enqueue_job

GRAPH_PROJECTION_JOB = "project_verified_graph"


def queue_graph_projection(
    connection: Connection,
    work_id: UUID,
    *,
    correlation_id: UUID,
    now: datetime,
) -> UUID | None:
    """Queue one job per authoritative digest; duplicate events keep the same run."""
    snapshot = authoritative_snapshot(connection, work_id)
    if snapshot is None:
        return None
    current = (
        connection.execute(
            select(graph_projection_states).where(
                graph_projection_states.c.research_work_id == work_id
            )
        )
        .mappings()
        .first()
    )
    if current is not None and current["desired_digest"] == snapshot.digest:
        return None
    job_id = enqueue_job(
        connection,
        kind=GRAPH_PROJECTION_JOB,
        payload={"research_work_id": str(work_id), "desired_digest": snapshot.digest},
        idempotency_key=f"graph:{work_id}:{snapshot.digest}",
        correlation_id=correlation_id,
        now=now,
    )
    if job_id is None:
        return None
    values = {
        "job_id": job_id,
        "desired_digest": snapshot.digest,
        "status": "QUEUED",
        "attempts": 0,
        "failure_code": None,
        "correlation_id": correlation_id,
        "requested_at": now,
        "completed_at": None,
    }
    if current is None:
        connection.execute(
            graph_projection_states.insert().values(research_work_id=work_id, **values)
        )
    else:
        connection.execute(
            update(graph_projection_states)
            .where(graph_projection_states.c.research_work_id == work_id)
            .values(**values)
        )
    return job_id


__all__ = ["GRAPH_PROJECTION_JOB", "queue_graph_projection"]
