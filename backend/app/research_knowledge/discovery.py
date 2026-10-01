"""Authorization-first related-work and lineage reads for RM-052."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, cast
from uuid import UUID

from sqlalchemy import Connection, select

from app.identity.public import Principal
from app.organization.public import get_department
from app.research_knowledge.graph import GRAPH_SCHEMA_VERSION, GraphRelationship
from app.research_knowledge.graph_adapter import GraphAdapterUnavailable, GraphStore
from app.research_knowledge.tables import (
    research_areas,
    research_search_documents,
    research_search_states,
)
from app.research_lifecycle.public import visible_work_search_query, work_access, work_scope

MAX_RELATED = 10


class DiscoveryRuleError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class WorkNode:
    research_work_id: UUID
    title: str
    research_type: str
    status: str
    department_id: UUID
    department_name: str


@dataclass(frozen=True, slots=True)
class AreaNode:
    research_area_id: UUID
    code: str
    name: str


@dataclass(frozen=True, slots=True)
class EdgeProvenance:
    source_type: str
    source_record_id: str
    validation_state: Literal["VERIFIED", "UNVERIFIED"]
    validated_at: str | None
    projection_version: str
    configuration_version: str | None = None
    index_version_id: str | None = None


@dataclass(frozen=True, slots=True)
class DiscoveryEdge:
    relationship_type: str
    source_work_id: UUID
    target_work_id: UUID
    basis: str
    kind: Literal["RECORDED", "ADVISORY"]
    confidence: float | None
    provenance: EdgeProvenance


@dataclass(frozen=True, slots=True)
class RelatedItem:
    work: WorkNode
    snippet: str | None
    relationship: DiscoveryEdge


@dataclass(frozen=True, slots=True)
class RelatedResult:
    root_work_id: UUID
    items: tuple[RelatedItem, ...]


@dataclass(frozen=True, slots=True)
class LineageResult:
    root_work_id: UUID
    nodes: tuple[WorkNode, ...]
    edges: tuple[DiscoveryEdge, ...]
    areas: tuple[AreaNode, ...]


@dataclass(frozen=True, slots=True)
class AreaGraphResult:
    area: AreaNode
    nodes: tuple[WorkNode, ...]
    edges: tuple[DiscoveryEdge, ...]


def _visible_work_ids(connection: Connection, principal: Principal) -> tuple[UUID, ...]:
    return tuple(sorted(connection.execute(visible_work_search_query(principal)).scalars()))


def _work_nodes(connection: Connection, work_ids: set[UUID]) -> dict[UUID, WorkNode]:
    nodes: dict[UUID, WorkNode] = {}
    for work_id in sorted(work_ids):
        scope = work_scope(connection, work_id)
        if scope is None:
            continue
        department = get_department(connection, scope.department_id)
        if department is None:
            continue
        nodes[work_id] = WorkNode(
            research_work_id=work_id,
            title=scope.title,
            research_type=scope.research_type,
            status=scope.status,
            department_id=scope.department_id,
            department_name=department.name,
        )
    return nodes


def _recorded_edge(relationship: GraphRelationship) -> DiscoveryEdge:
    properties = relationship.properties
    confidence = properties.get("confidence")
    return DiscoveryEdge(
        relationship_type=relationship.relationship_type,
        source_work_id=relationship.start_pg_id,
        target_work_id=relationship.end_pg_id,
        basis=str(properties.get("basis", "VERIFIED_RELATIONSHIP")),
        kind="RECORDED",
        confidence=None if confidence is None else float(confidence),
        provenance=EdgeProvenance(
            source_type=str(properties.get("source_type", "AUTHORITATIVE_RECORD")),
            source_record_id=str(
                properties.get("source_record_id", properties.get("relationship_record_id", ""))
            ),
            validation_state="VERIFIED",
            validated_at=cast(str | None, properties.get("validated_at")),
            projection_version=GRAPH_SCHEMA_VERSION,
        ),
    )


def _authorized_relationships(
    graph: GraphStore,
    allowed_work_ids: tuple[UUID, ...],
    relationship_types: tuple[str, ...],
    *,
    source_work_id: UUID | None = None,
    area_id: UUID | None = None,
) -> tuple[GraphRelationship, ...]:
    try:
        relationships = graph.authorized_relationships(
            allowed_work_ids,
            relationship_types,
            source_work_id=source_work_id,
            area_id=area_id,
        )
    except GraphAdapterUnavailable as error:
        raise DiscoveryRuleError(
            503, "graph_unavailable", "Relationship exploration is temporarily unavailable."
        ) from error
    allowed = set(allowed_work_ids)
    return tuple(
        relationship
        for relationship in relationships
        if relationship.start_label == "ResearchWork"
        and relationship.start_pg_id in allowed
        and (
            relationship.relationship_type == "BELONGS_TO"
            or (relationship.end_label == "ResearchWork" and relationship.end_pg_id in allowed)
        )
    )


def _latest_search_documents(
    connection: Connection, allowed_work_ids: tuple[UUID, ...]
) -> dict[UUID, dict[str, object]]:
    if not allowed_work_ids:
        return {}
    rows = connection.execute(
        select(research_search_documents)
        .join(
            research_search_states,
            research_search_states.c.submission_version_id
            == research_search_documents.c.submission_version_id,
        )
        .where(
            research_search_documents.c.research_work_id.in_(allowed_work_ids),
            research_search_states.c.status == "READY",
            research_search_states.c.source_digest == research_search_documents.c.source_digest,
        )
        .order_by(
            research_search_documents.c.research_work_id,
            research_search_documents.c.submitted_at.desc(),
            research_search_documents.c.submission_version_id.desc(),
        )
    ).mappings()
    latest: dict[UUID, dict[str, object]] = {}
    for row in rows:
        latest.setdefault(row["research_work_id"], dict(row))
    return latest


def _float_vector(value: object) -> list[float] | None:
    if not isinstance(value, list):
        return None
    values: list[float] = []
    for item in cast(list[object], value):
        if not isinstance(item, (int, float)):
            return None
        values.append(float(item))
    return values


def _cosine(left: object, right: object) -> float | None:
    left_values = _float_vector(left)
    right_values = _float_vector(right)
    if left_values is None or right_values is None or len(left_values) != len(right_values):
        return None
    return max(
        0.0,
        min(1.0, sum(a * b for a, b in zip(left_values, right_values, strict=True))),
    )


def related_work(
    connection: Connection,
    principal: Principal,
    graph: GraphStore,
    work_id: UUID,
    *,
    now: datetime,
) -> RelatedResult:
    if work_access(connection, principal, work_id, now=now) is None:
        raise DiscoveryRuleError(404, "research_work_not_found", "Research work was not found.")
    allowed_ids = _visible_work_ids(connection, principal)
    allowed = set(allowed_ids)
    recorded = _authorized_relationships(
        graph, allowed_ids, ("RELATED_TO",), source_work_id=work_id
    )
    involved = {
        endpoint
        for edge in recorded
        for endpoint in (edge.start_pg_id, edge.end_pg_id)
        if endpoint != work_id and endpoint in allowed
    }
    nodes = _work_nodes(connection, involved)
    items: list[RelatedItem] = []
    recorded_targets: set[UUID] = set()
    for relationship in recorded:
        other = (
            relationship.end_pg_id
            if relationship.start_pg_id == work_id
            else relationship.start_pg_id
        )
        if other not in nodes:
            continue
        recorded_targets.add(other)
        items.append(RelatedItem(nodes[other], None, _recorded_edge(relationship)))

    documents = _latest_search_documents(connection, allowed_ids)
    source = documents.get(work_id)
    if source is not None:
        source_keywords = {str(item).casefold() for item in cast(list[object], source["keywords"])}
        scored: list[tuple[float, str, RelatedItem]] = []
        candidate_nodes = _work_nodes(connection, set(documents) - {work_id} - recorded_targets)
        for candidate_id, document in documents.items():
            if candidate_id == work_id or candidate_id in recorded_targets:
                continue
            node = candidate_nodes.get(candidate_id)
            if node is None:
                continue
            candidate_keywords = {
                str(item).casefold() for item in cast(list[object], document["keywords"])
            }
            shared = tuple(sorted(source_keywords & candidate_keywords))
            semantic = _cosine(source.get("embedding"), document.get("embedding"))
            if not shared and (semantic is None or semantic <= 0):
                continue
            keyword_score = len(shared) / max(1, len(source_keywords | candidate_keywords))
            score = keyword_score if semantic is None else 0.45 * keyword_score + 0.55 * semantic
            basis = "SHARED_KEYWORDS" if semantic is None else "SEMANTIC_SIMILARITY"
            edge = DiscoveryEdge(
                relationship_type="RELATED_TO",
                source_work_id=work_id,
                target_work_id=candidate_id,
                basis=basis,
                kind="ADVISORY",
                confidence=score,
                provenance=EdgeProvenance(
                    source_type="RM050_SEARCH_PROJECTION",
                    source_record_id=str(document["submission_version_id"]),
                    validation_state="UNVERIFIED",
                    validated_at=None,
                    projection_version=GRAPH_SCHEMA_VERSION,
                    configuration_version=str(document["configuration_version"]),
                    index_version_id=None
                    if document["index_version_id"] is None
                    else str(document["index_version_id"]),
                ),
            )
            snippet = str(document["abstract"])[:240]
            scored.append((score, str(candidate_id), RelatedItem(node, snippet, edge)))
        scored.sort(key=lambda item: (-item[0], item[1]))
        items.extend(item[2] for item in scored[:MAX_RELATED])
    return RelatedResult(work_id, tuple(items[:MAX_RELATED]))


def lineage(
    connection: Connection,
    principal: Principal,
    graph: GraphStore,
    work_id: UUID,
    *,
    now: datetime,
) -> LineageResult:
    if work_access(connection, principal, work_id, now=now) is None:
        raise DiscoveryRuleError(404, "research_work_not_found", "Research work was not found.")
    allowed_ids = _visible_work_ids(connection, principal)
    relationships = _authorized_relationships(
        graph,
        allowed_ids,
        ("EXTENDS", "INSPIRED_BY"),
        source_work_id=work_id,
    )
    work_ids = {
        endpoint
        for relationship in relationships
        for endpoint in (relationship.start_pg_id, relationship.end_pg_id)
    } | {work_id}
    nodes = _work_nodes(connection, work_ids)
    edges = tuple(
        _recorded_edge(item)
        for item in relationships
        if item.start_pg_id in nodes and item.end_pg_id in nodes
    )
    area_relationships = _authorized_relationships(
        graph, allowed_ids, ("BELONGS_TO",), source_work_id=work_id
    )
    area_ids = {item.end_pg_id for item in area_relationships if item.start_pg_id == work_id}
    area_rows = connection.execute(
        select(research_areas).where(
            research_areas.c.id.in_(area_ids), research_areas.c.active.is_(True)
        )
    ).mappings()
    areas = tuple(
        sorted(
            (AreaNode(row["id"], str(row["code"]), str(row["name"])) for row in area_rows),
            key=lambda item: (item.name.casefold(), str(item.research_area_id)),
        )
    )
    return LineageResult(
        work_id,
        tuple(sorted(nodes.values(), key=lambda item: str(item.research_work_id))),
        edges,
        areas,
    )


def area_graph(
    connection: Connection,
    principal: Principal,
    graph: GraphStore,
    area_id: UUID,
) -> AreaGraphResult:
    allowed_ids = _visible_work_ids(connection, principal)
    relationships = _authorized_relationships(graph, allowed_ids, ("BELONGS_TO",), area_id=area_id)
    work_ids = {
        item.start_pg_id
        for item in relationships
        if item.end_label == "ResearchArea" and item.end_pg_id == area_id
    }
    nodes = _work_nodes(connection, work_ids)
    if not nodes:
        raise DiscoveryRuleError(404, "research_area_not_found", "Research area was not found.")
    area_row = (
        connection.execute(
            select(research_areas).where(
                research_areas.c.id == area_id, research_areas.c.active.is_(True)
            )
        )
        .mappings()
        .first()
    )
    if area_row is None:
        raise DiscoveryRuleError(404, "research_area_not_found", "Research area was not found.")
    area = AreaNode(area_row["id"], str(area_row["code"]), str(area_row["name"]))
    edges = tuple(
        _recorded_edge(item)
        for item in relationships
        if item.start_pg_id in nodes and item.end_pg_id == area_id
    )
    return AreaGraphResult(
        area,
        tuple(
            sorted(
                nodes.values(), key=lambda item: (item.title.casefold(), str(item.research_work_id))
            )
        ),
        edges,
    )


__all__ = [
    "AreaGraphResult",
    "AreaNode",
    "DiscoveryEdge",
    "DiscoveryRuleError",
    "EdgeProvenance",
    "LineageResult",
    "RelatedItem",
    "RelatedResult",
    "WorkNode",
    "area_graph",
    "lineage",
    "related_work",
]
