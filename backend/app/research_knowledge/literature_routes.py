"""Published literature for a proposal, from OpenAlex (RM-115, ADR-019)."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import Engine

from app.identity.public import (
    Capability,
    Principal,
    database_engine,
    require_capability,
    utc_now,
)
from app.integrations.public import ScholarlyLiteratureProvider
from app.research_knowledge.literature import (
    LiteratureRuleError,
    LiteratureView,
    latest_search,
    request_search,
)
from app.system.problems import ApplicationProblem

router = APIRouter()

EngineDependency = Annotated[Engine, Depends(database_engine)]
# Only the proposal's owner searches and reads (owner decision, #128).
Researcher = Annotated[Principal, Depends(require_capability(Capability.WORKSPACE_RESEARCH))]
_RULE_STATUS = {"not_found": 404, "invalid": 422, "unavailable": 409}
PROVIDER_NAMES = {"openalex": "OpenAlex"}


@contextmanager
def rules() -> Generator[None]:
    try:
        yield
    except LiteratureRuleError as error:
        raise ApplicationProblem(_RULE_STATUS[error.kind], error.code, error.message) from error


def _provider(request: Request) -> ScholarlyLiteratureProvider | None:
    return getattr(request.app.state, "scholarly_provider", None)


class WorkView(BaseModel):
    rank: int
    title: str
    # The first three authors; ``author_count`` is how many there are in all.
    authors: list[str]
    author_count: int
    year: int | None
    venue: str | None
    cited_by_count: int
    doi: str | None
    # Where the title links: the DOI, else the provider's page for the work.
    url: str
    open_access_url: str | None


class ProviderView(BaseModel):
    id: str
    name: str
    adapter_version: str


class QueryView(BaseModel):
    """Exactly what was sent to the provider (policy §4.3)."""

    title: str
    keywords: list[str]
    text: str


class SearchView(BaseModel):
    id: UUID
    version_id: UUID
    version_number: int
    status: Literal["queued", "running", "completed", "failed"]
    # unavailable, rate_limited or rejected, when the search failed.
    failure_kind: str | None
    # Eight characters for support, when the search failed.
    failure_reference: str | None
    provider: ProviderView
    query: QueryView
    requested_at: datetime
    completed_at: datetime | None
    # How many works the provider found in all; ``works`` holds the first ten.
    total_results: int | None
    works: list[WorkView]


class LiteratureResponse(BaseModel):
    """The owner's latest search of the proposal, and whether searching is on."""

    enabled: bool
    reference_version_number: int
    search: SearchView | None


def _view(view: LiteratureView, enabled: bool) -> LiteratureResponse:
    search = view.search
    return LiteratureResponse(
        enabled=enabled,
        reference_version_number=view.reference_version_number,
        search=None
        if search is None
        else SearchView(
            id=search.id,
            version_id=search.version_id,
            version_number=search.version_number,
            status=search.status,
            failure_kind=search.failure_kind,
            failure_reference=str(search.id).replace("-", "")[:8].upper()
            if search.status == "failed"
            else None,
            provider=ProviderView(
                id=search.provider,
                name=PROVIDER_NAMES.get(search.provider, search.provider),
                adapter_version=search.adapter_version,
            ),
            query=QueryView(
                title=search.query_title,
                keywords=list(search.query_keywords),
                text=search.query_text,
            ),
            requested_at=search.requested_at,
            completed_at=search.completed_at,
            total_results=search.total_results,
            works=[
                WorkView(
                    rank=work.rank,
                    title=work.title,
                    authors=list(work.authors),
                    author_count=work.author_count,
                    year=work.year,
                    venue=work.venue,
                    cited_by_count=work.cited_by_count,
                    doi=work.doi,
                    url=work.landing_url,
                    open_access_url=work.open_access_url,
                )
                for work in search.works
            ],
        ),
    )


@router.get("/proposals/{proposal_id}/literature", response_model=LiteratureResponse)
def literature_route(
    proposal_id: UUID, request: Request, principal: Researcher, engine: EngineDependency
) -> LiteratureResponse:
    """The owner's latest literature search of this proposal, if any."""
    with rules(), engine.connect() as connection:
        view = latest_search(connection, principal, proposal_id)
    return _view(view, _provider(request) is not None)


@router.post(
    "/proposal-versions/{version_id}/literature-searches",
    response_model=LiteratureResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def search_route(
    version_id: UUID,
    request: Request,
    response: Response,
    principal: Researcher,
    engine: EngineDependency,
) -> LiteratureResponse:
    """Search for published literature on this revision's title and keywords.

    ``202`` when a search is queued; ``200`` with the pending search, or a completed one
    for the same title and keywords from the last 7 days, instead of asking again.
    """
    provider = _provider(request)
    with rules(), engine.begin() as connection:
        _search_id, proposal_id, created = request_search(
            connection, principal, version_id, provider=provider, now=utc_now()
        )
        view = latest_search(connection, principal, proposal_id)
    if not created:
        response.status_code = status.HTTP_200_OK
    return _view(view, provider is not None)
