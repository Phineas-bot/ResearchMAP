"""Read-only reconciliation and controlled full rebuild operations for RM-051."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, select, update

from app.governance_audit.public import record_audit
from app.research_knowledge.graph import GRAPH_SCHEMA_VERSION, ReconciliationReport, reconcile
from app.research_knowledge.graph_adapter import GraphStore
from app.research_knowledge.graph_projection import authoritative_snapshots
from app.research_knowledge.tables import graph_projection_states


@dataclass(frozen=True, slots=True)
class GraphReconciliation:
    work_reports: tuple[ReconciliationReport, ...]
    extra_work_ids: tuple[UUID, ...]
    extra_node_keys: tuple[tuple[str, str], ...]
    extra_relationship_keys: tuple[tuple[str, str, str, str, str], ...]

    @property
    def in_sync(self) -> bool:
        return (
            not self.extra_work_ids
            and not self.extra_node_keys
            and not self.extra_relationship_keys
            and all(report.in_sync for report in self.work_reports)
        )


@dataclass(frozen=True, slots=True)
class GraphProjectionStatus:
    research_work_id: UUID
    status: str
    lagged: bool
    attempts: int
    failure_code: str | None
    desired_digest: str
    projected_digest: str | None
    requested_at: datetime
    completed_at: datetime | None


def projection_status(connection: Connection) -> tuple[GraphProjectionStatus, ...]:
    """Operator-safe checkpoint and lag details, with no graph or research content."""
    rows = connection.execute(
        select(graph_projection_states).order_by(graph_projection_states.c.research_work_id)
    ).mappings()
    return tuple(
        GraphProjectionStatus(
            research_work_id=row["research_work_id"],
            status=row["status"],
            lagged=row["status"] != "SYNCED" or row["projected_digest"] != row["desired_digest"],
            attempts=row["attempts"],
            failure_code=row["failure_code"],
            desired_digest=row["desired_digest"],
            projected_digest=row["projected_digest"],
            requested_at=row["requested_at"],
            completed_at=row["completed_at"],
        )
        for row in rows
    )


def reconcile_graph(connection: Connection, graph: GraphStore) -> GraphReconciliation:
    """Compare managed graph elements with PostgreSQL without modifying either store."""
    expected = authoritative_snapshots(connection)
    expected_ids = {snapshot.work_id for snapshot in expected}
    actual_ids = set(graph.work_ids())
    expected_node_keys = {node.key for snapshot in expected for node in snapshot.nodes}
    expected_relationship_keys = {
        relationship.key for snapshot in expected for relationship in snapshot.relationships
    }
    inventory = graph.inventory()
    return GraphReconciliation(
        work_reports=tuple(
            reconcile(snapshot, graph.read_work(snapshot.work_id)) for snapshot in expected
        ),
        extra_work_ids=tuple(sorted(actual_ids - expected_ids)),
        extra_node_keys=tuple(sorted(set(inventory.node_keys) - expected_node_keys)),
        extra_relationship_keys=tuple(
            sorted(set(inventory.relationship_keys) - expected_relationship_keys)
        ),
    )


def rebuild_graph(
    connection: Connection,
    graph: GraphStore,
    *,
    correlation_id: UUID,
    now: datetime,
) -> tuple[str, ...]:
    """Atomically replace only the managed Neo4j namespace from an ordered PG snapshot."""
    snapshots = authoritative_snapshots(connection)
    graph.replace_all(snapshots)
    for snapshot in snapshots:
        current = connection.execute(
            select(graph_projection_states.c.research_work_id).where(
                graph_projection_states.c.research_work_id == snapshot.work_id
            )
        ).first()
        values = {
            "job_id": None,
            "desired_digest": snapshot.digest,
            "projected_digest": snapshot.digest,
            "status": "SYNCED",
            "attempts": 1,
            "failure_code": None,
            "correlation_id": correlation_id,
            "requested_at": now,
            "completed_at": now,
        }
        if current is None:
            connection.execute(
                graph_projection_states.insert().values(research_work_id=snapshot.work_id, **values)
            )
        else:
            connection.execute(
                update(graph_projection_states)
                .where(graph_projection_states.c.research_work_id == snapshot.work_id)
                .values(**values)
            )
        record_audit(
            connection,
            action="knowledge_graph.projection_rebuilt",
            resource_type="research_work",
            resource_id=snapshot.work_id,
            actor_user_id=None,
            actor_role="operator",
            occurred_at=now,
            details={"projection_version": GRAPH_SCHEMA_VERSION},
        )
    return tuple(snapshot.digest for snapshot in snapshots)


__all__ = [
    "GraphProjectionStatus",
    "GraphReconciliation",
    "projection_status",
    "rebuild_graph",
    "reconcile_graph",
]
