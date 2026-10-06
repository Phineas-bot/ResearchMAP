"""Assemble provider-neutral graph snapshots from public authoritative boundaries."""

from uuid import UUID

from sqlalchemy import Connection, select

from app.documents_submissions.public import graph_outputs
from app.research_knowledge.graph import GraphNode, GraphRelationship, GraphSnapshot
from app.research_knowledge.tables import (
    research_areas,
    research_relationships,
    research_work_areas,
    research_work_technologies,
    technologies,
)
from app.research_lifecycle.public import graph_work_ids, graph_work_source, work_scope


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
    area_rows = connection.execute(
        select(research_work_areas, research_areas.c.code, research_areas.c.name)
        .join(research_areas, research_areas.c.id == research_work_areas.c.research_area_id)
        .where(
            research_work_areas.c.research_work_id == work_id,
            research_work_areas.c.validation_state == "VERIFIED",
            # RM-095 D1: a deactivated area stays on the works already verified with it.
        )
        .order_by(research_areas.c.code, research_areas.c.id)
    ).mappings()
    for row in area_rows:
        area_id = row["research_area_id"]
        add(GraphNode("ResearchArea", area_id, {"code": row["code"], "name": row["name"]}))
        relationships.append(
            GraphRelationship(
                "BELONGS_TO",
                "ResearchWork",
                work_id,
                "ResearchArea",
                area_id,
                {
                    "classification_record_id": str(row["id"]),
                    "basis": "VERIFIED_CLASSIFICATION",
                    "source_type": row["source_type"],
                    "source_record_id": str(row["source_record_id"]),
                    "validation_state": row["validation_state"],
                    "validator_user_id": str(row["validated_by"]),
                    "validated_at": row["validated_at"].isoformat(),
                },
            )
        )
    technology_rows = connection.execute(
        select(research_work_technologies, technologies.c.code, technologies.c.name)
        .join(technologies, technologies.c.id == research_work_technologies.c.technology_id)
        .where(
            research_work_technologies.c.research_work_id == work_id,
            research_work_technologies.c.validation_state == "VERIFIED",
        )
        .order_by(technologies.c.code, technologies.c.id)
    ).mappings()
    for row in technology_rows:
        technology_id = row["technology_id"]
        add(GraphNode("Technology", technology_id, {"code": row["code"], "name": row["name"]}))
        relationships.append(
            GraphRelationship(
                "USES",
                "ResearchWork",
                work_id,
                "Technology",
                technology_id,
                {
                    "classification_record_id": str(row["id"]),
                    "basis": "VERIFIED_CLASSIFICATION",
                    "source_type": row["source_type"],
                    "source_record_id": str(row["source_record_id"]),
                    "validation_state": row["validation_state"],
                    "validator_user_id": str(row["validated_by"]),
                    "validated_at": row["validated_at"].isoformat(),
                },
            )
        )
    relationship_rows = connection.execute(
        select(research_relationships)
        .where(
            research_relationships.c.source_work_id == work_id,
            research_relationships.c.validation_state == "VERIFIED",
        )
        .order_by(
            research_relationships.c.relationship_type,
            research_relationships.c.target_work_id,
        )
    ).mappings()
    for row in relationship_rows:
        target = work_scope(connection, row["target_work_id"])
        if target is None:
            continue
        add(
            GraphNode(
                "ResearchWork",
                target.research_work_id,
                {
                    "title": target.title,
                    "research_type": target.research_type,
                    "status": target.status,
                    "department_id": str(target.department_id),
                    "faculty_id": str(target.faculty_id),
                },
            )
        )
        properties = {
            "relationship_record_id": str(row["id"]),
            "basis": row["basis"],
            "source_type": row["source_type"],
            "source_record_id": str(row["source_record_id"]),
            "validation_state": row["validation_state"],
            "validator_user_id": str(row["validated_by"]),
            "validated_at": row["validated_at"].isoformat(),
        }
        if row["confidence"] is not None:
            properties["confidence"] = str(row["confidence"])
        relationships.append(
            GraphRelationship(
                row["relationship_type"],
                "ResearchWork",
                work_id,
                "ResearchWork",
                target.research_work_id,
                properties,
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
