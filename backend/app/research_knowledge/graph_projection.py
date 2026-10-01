"""Assemble provider-neutral graph snapshots from public authoritative boundaries."""

from uuid import UUID

from sqlalchemy import Connection

from app.documents_submissions.public import graph_outputs
from app.research_knowledge.graph import GraphNode, GraphRelationship, GraphSnapshot
from app.research_lifecycle.public import graph_work_ids, graph_work_source


def authoritative_snapshot(connection: Connection, work_id: UUID) -> GraphSnapshot | None:
    """Read the complete current verified graph for one ResearchWork from PostgreSQL."""
    source = graph_work_source(connection, work_id)
    if source is None:
        return None

    nodes: dict[tuple[str, UUID], GraphNode] = {}

    def add(node: GraphNode) -> None:
        nodes[(node.label, node.pg_id)] = node

    add(
        GraphNode(
            "ResearchWork",
            work_id,
            {
                "title": source.work.title,
                "research_type": source.work.research_type,
                "status": source.work.status,
                "department_id": str(source.work.department_id),
                "faculty_id": str(source.work.faculty_id),
            },
        )
    )
    relationships: list[GraphRelationship] = []
    for participation in source.participations:
        add(GraphNode("Researcher", participation.user_id, {}))
        relationships.append(
            GraphRelationship(
                "CONTRIBUTED_TO",
                "Researcher",
                participation.user_id,
                "ResearchWork",
                work_id,
                {
                    "role": participation.contribution_role,
                    "source_record_id": str(participation.participation_id),
                },
            )
        )
    for assignment in source.assignments:
        add(GraphNode("Researcher", assignment.user_id, {}))
        relationships.append(
            GraphRelationship(
                "SUPERVISED" if assignment.role == "supervisor" else "REVIEWED",
                "Researcher",
                assignment.user_id,
                "ResearchWork",
                work_id,
                {"role": assignment.role, "source_record_id": str(assignment.assignment_id)},
            )
        )
    for output in graph_outputs(connection, work_id):
        add(GraphNode("ResearchOutput", output.output_id, {"output_type": output.output_type}))
        relationships.append(
            GraphRelationship(
                "PRODUCED",
                "ResearchWork",
                work_id,
                "ResearchOutput",
                output.output_id,
                {"source_record_id": str(output.output_id)},
            )
        )
    return GraphSnapshot.build(
        work_id=work_id,
        nodes=tuple(nodes.values()),
        relationships=tuple(relationships),
    )


def authoritative_snapshots(connection: Connection) -> tuple[GraphSnapshot, ...]:
    """Stable complete source set used by reconciliation and full rebuild."""
    snapshots = (
        authoritative_snapshot(connection, work_id) for work_id in graph_work_ids(connection)
    )
    return tuple(snapshot for snapshot in snapshots if snapshot is not None)


__all__ = ["authoritative_snapshot", "authoritative_snapshots"]
