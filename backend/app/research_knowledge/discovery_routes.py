"""Safe internal discovery APIs for related work and verified lineage."""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import Connection, Engine

from app.identity.public import Principal, database_engine, require_principal, utc_now
from app.research_knowledge.discovery import (
    AreaGraphResult,
    AreaNode,
    DiscoveryEdge,
    DiscoveryRuleError,
    LineageResult,
    RelatedResult,
    WorkNode,
    area_graph,
    lineage,
    related_work,
)
from app.research_knowledge.graph_adapter import GraphStore, Neo4jGraphAdapter
from app.system.problems import ApplicationProblem
from app.system.settings import RuntimeSettings

router = APIRouter()
EngineDependency = Annotated[Engine, Depends(database_engine)]
Viewer = Annotated[Principal, Depends(require_principal)]


def graph_reader(request: Request) -> Generator[GraphStore]:
    injected: GraphStore | None = getattr(request.app.state, "graph_store", None)
    if injected is not None:
        yield injected
        return
    settings: RuntimeSettings = request.app.state.runtime_settings
    graph = Neo4jGraphAdapter(
        settings.neo4j_uri,
        settings.neo4j_user,
        settings.neo4j_password,
        timeout_seconds=settings.dependency_timeout_seconds,
    )
    try:
        yield graph
    finally:
        graph.close()


GraphDependency = Annotated[GraphStore, Depends(graph_reader)]


@contextmanager
def discovery_read(engine: Engine) -> Generator[Connection]:
    try:
        with engine.connect() as connection:
            yield connection
    except DiscoveryRuleError as error:
        raise ApplicationProblem(error.status, error.code, error.message) from error


class WorkNodeView(BaseModel):
    research_work_id: UUID
    title: str
    research_type: str
    status: str
    department_id: UUID
    department_name: str
    research_work_url: str


class AreaNodeView(BaseModel):
    research_area_id: UUID
    code: str
    name: str
    graph_url: str


class ProvenanceView(BaseModel):
    source_type: str
    source_record_id: str
    validation_state: Literal["VERIFIED", "UNVERIFIED"]
    validated_at: str | None
    projection_version: str
    configuration_version: str | None
    index_version_id: str | None


class EdgeView(BaseModel):
    relationship_type: str
    source_id: UUID
    target_id: UUID
    basis: str
    kind: Literal["RECORDED", "ADVISORY"]
    confidence: float | None
    provenance: ProvenanceView


class RelatedItemView(WorkNodeView):
    snippet: str | None
    relationship: EdgeView


class RelatedPageView(BaseModel):
    root_work_id: UUID
    visibility: Literal["AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY"]
    total: int
    items: list[RelatedItemView]


class LineageView(BaseModel):
    root_work_id: UUID
    visibility: Literal["AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY"]
    total: int
    nodes: list[WorkNodeView]
    edges: list[EdgeView]
    areas: list[AreaNodeView]


class AreaGraphView(BaseModel):
    area: AreaNodeView
    visibility: Literal["AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY"]
    total: int
    nodes: list[WorkNodeView]
    edges: list[EdgeView]


def _work(node: WorkNode) -> WorkNodeView:
    return WorkNodeView(
        research_work_id=node.research_work_id,
        title=node.title,
        research_type=node.research_type,
        status=node.status,
        department_id=node.department_id,
        department_name=node.department_name,
        research_work_url=f"/research-works/{node.research_work_id}",
    )


def _area(area: AreaNode) -> AreaNodeView:
    return AreaNodeView(
        research_area_id=area.research_area_id,
        code=area.code,
        name=area.name,
        graph_url=f"/graph/research-areas/{area.research_area_id}",
    )


def _edge(edge: DiscoveryEdge) -> EdgeView:
    provenance = edge.provenance
    return EdgeView(
        relationship_type=edge.relationship_type,
        source_id=edge.source_work_id,
        target_id=edge.target_work_id,
        basis=edge.basis,
        kind=edge.kind,
        confidence=edge.confidence,
        provenance=ProvenanceView(
            source_type=provenance.source_type,
            source_record_id=provenance.source_record_id,
            validation_state=provenance.validation_state,
            validated_at=provenance.validated_at,
            projection_version=provenance.projection_version,
            configuration_version=provenance.configuration_version,
            index_version_id=provenance.index_version_id,
        ),
    )


def _related(result: RelatedResult) -> RelatedPageView:
    return RelatedPageView(
        root_work_id=result.root_work_id,
        visibility="AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY",
        total=len(result.items),
        items=[
            RelatedItemView(
                **_work(item.work).model_dump(),
                snippet=item.snippet,
                relationship=_edge(item.relationship),
            )
            for item in result.items
        ],
    )


def _lineage(result: LineageResult) -> LineageView:
    return LineageView(
        root_work_id=result.root_work_id,
        visibility="AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY",
        total=len(result.edges),
        nodes=[_work(node) for node in result.nodes],
        edges=[_edge(edge) for edge in result.edges],
        areas=[_area(area) for area in result.areas],
    )


def _area_graph(result: AreaGraphResult) -> AreaGraphView:
    return AreaGraphView(
        area=_area(result.area),
        visibility="AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY",
        total=len(result.nodes),
        nodes=[_work(node) for node in result.nodes],
        edges=[_edge(edge) for edge in result.edges],
    )


@router.get("/research-works/{work_id}/related", response_model=RelatedPageView)
def read_related_work(
    work_id: UUID,
    principal: Viewer,
    engine: EngineDependency,
    graph: GraphDependency,
) -> RelatedPageView:
    with discovery_read(engine) as connection:
        return _related(related_work(connection, principal, graph, work_id, now=utc_now()))


@router.get("/research-works/{work_id}/lineage", response_model=LineageView)
def read_lineage(
    work_id: UUID,
    principal: Viewer,
    engine: EngineDependency,
    graph: GraphDependency,
) -> LineageView:
    with discovery_read(engine) as connection:
        return _lineage(lineage(connection, principal, graph, work_id, now=utc_now()))


@router.get("/graph/research-areas/{area_id}", response_model=AreaGraphView)
def read_area_graph(
    area_id: UUID,
    principal: Viewer,
    engine: EngineDependency,
    graph: GraphDependency,
) -> AreaGraphView:
    with discovery_read(engine) as connection:
        return _area_graph(area_graph(connection, principal, graph, area_id))


__all__ = ["router"]
