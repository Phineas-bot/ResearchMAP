"""Authenticated API for authorization-first institutional research search."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import Connection, Engine

from app.identity.public import (
    Capability,
    Principal,
    database_engine,
    require_any_capability,
)
from app.intelligence.embeddings import Embedder, EmbedderProvider, ModelUnavailableError
from app.research_knowledge.search import SearchRuleError, search
from app.system.problems import ApplicationProblem

router = APIRouter()
EngineDependency = Annotated[Engine, Depends(database_engine)]
SearchViewer = Annotated[
    Principal,
    Depends(
        require_any_capability(
            Capability.WORKSPACE_RESEARCH,
            Capability.WORKSPACE_SUPERVISION,
            Capability.WORKSPACE_REVIEW,
            Capability.WORKSPACE_DEPARTMENT,
            Capability.WORKSPACE_FACULTY,
            Capability.WORKSPACE_RESEARCH_ADMINISTRATION,
        )
    ),
]
RESEARCH_TYPES = frozenset({"BSC_PROJECT", "MASTERS_THESIS", "FACULTY_RESEARCH"})
RESEARCH_TYPE_LABELS = {
    "BSC_PROJECT": "BSc project",
    "MASTERS_THESIS": "Master's thesis",
    "FACULTY_RESEARCH": "Faculty research",
}


def search_embedders(request: Request) -> EmbedderProvider:
    provider: EmbedderProvider = request.app.state.search_embedders
    return provider


SearchEmbedders = Annotated[EmbedderProvider, Depends(search_embedders)]


@contextmanager
def _read(engine: Engine) -> Generator[Connection]:
    try:
        with engine.connect() as connection:
            yield connection
    except SearchRuleError as error:
        raise ApplicationProblem(error.status, error.code, error.message) from error


class ModelView(BaseModel):
    name: str
    revision: str
    weights_sha256: str
    dimensions: int
    preprocessing_version: str


class FacetView(BaseModel):
    value: str
    label: str
    count: int


class SearchResultView(BaseModel):
    research_work_id: UUID
    submission_version_id: UUID
    title: str
    abstract: str
    keywords: list[str]
    research_type: str
    status: str
    department_id: UUID
    department_name: str
    submitted_at: datetime
    score: float
    keyword_score: float
    semantic_similarity: float | None
    matched_fields: list[str]
    snippet: str
    research_work_url: str


class SearchPageView(BaseModel):
    query: str
    mode: Literal["HYBRID", "KEYWORD_ONLY"]
    index_state: Literal["READY", "STALE", "UNAVAILABLE"]
    degraded_reason: str | None
    configuration_version: str
    model: ModelView | None
    visibility: Literal["AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY"]
    total: int
    research_type_facets: list[FacetView]
    department_facets: list[FacetView]
    items: list[SearchResultView]
    next_cursor: str | None


@router.get("/research-search", response_model=SearchPageView)
def research_search_route(
    principal: SearchViewer,
    engine: EngineDependency,
    embedders: SearchEmbedders,
    q: Annotated[str, Query(min_length=2, max_length=200)],
    research_type: Annotated[list[str] | None, Query()] = None,
    department_id: Annotated[list[UUID] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: str | None = None,
) -> SearchPageView:
    requested_types = tuple(research_type or ())
    if any(value not in RESEARCH_TYPES for value in requested_types):
        raise ApplicationProblem(
            422, "invalid_research_type", "One or more research types are invalid."
        )
    embedder: Embedder | None
    try:
        embedder = embedders.get()
    except ModelUnavailableError:
        embedder = None
    with _read(engine) as connection:
        result = search(
            connection,
            principal,
            embedder,
            query=q,
            research_types=requested_types,
            department_ids=tuple(department_id or ()),
            limit=limit,
            cursor=cursor,
            pinned_model=embedders.spec,
        )
    return SearchPageView(
        query=" ".join(q.split()),
        mode=result.mode,
        index_state=result.index_state,
        degraded_reason=result.degraded_reason,
        configuration_version=result.configuration_version,
        model=None if result.model is None else ModelView(**result.model),
        visibility="AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY",
        total=result.total,
        research_type_facets=[
            FacetView(value=value, label=RESEARCH_TYPE_LABELS[value], count=count)
            for value, count in sorted(result.research_type_facets.items())
        ],
        department_facets=[
            FacetView(value=str(value), label=label, count=count)
            for value, (label, count) in sorted(
                result.department_facets.items(), key=lambda item: item[1][0]
            )
        ],
        items=[
            SearchResultView(
                research_work_id=item.research_work_id,
                submission_version_id=item.submission_version_id,
                title=item.title,
                abstract=item.abstract,
                keywords=list(item.keywords),
                research_type=item.research_type,
                status=item.status,
                department_id=item.department_id,
                department_name=item.department_name,
                submitted_at=item.submitted_at,
                score=item.score,
                keyword_score=item.keyword_score,
                semantic_similarity=item.semantic_similarity,
                matched_fields=list(item.matched_fields),
                snippet=item.snippet,
                research_work_url=f"/research-works/{item.research_work_id}",
            )
            for item in result.items
        ],
        next_cursor=result.next_cursor,
    )


__all__ = ["router"]
