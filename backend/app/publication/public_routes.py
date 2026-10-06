"""Anonymous public research endpoints (RM-071).

No session, CSRF or role is read here. Every response is built from the publication
projection in ``portal`` and is never cached, so a withdrawal takes effect on the next
request. Unknown, unapproved, embargoed and withdrawn records are the same ``404``.
"""

import base64
import logging
from collections.abc import Iterator
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import Engine

from app.documents_submissions.public import (
    StoredFileIntegrityError,
    SubmissionFileStore,
    read_chunks,
    verified_clean_file,
)
from app.identity.public import database_engine
from app.publication.portal import (
    MAX_PAGE_SIZE,
    MAX_QUERY_CHARACTERS,
    PAGE_SIZE,
    PublicDepartmentCount,
    PublicResearch,
    public_file,
    public_organization_counts,
    public_research,
    public_research_areas,
    search_public_research,
)
from app.system.problems import ApplicationProblem

LOGGER = logging.getLogger(__name__)
router = APIRouter()
EngineDependency = Annotated[Engine, Depends(database_engine)]
NO_STORE = "no-store"
_EXTENSIONS = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
}


def _store(request: Request) -> SubmissionFileStore:
    return request.app.state.submission_store


Store = Annotated[SubmissionFileStore, Depends(_store)]


class PublicFullTextView(BaseModel):
    available: bool
    media_type: str | None
    available_from: datetime | None


class PublicResearchView(BaseModel):
    identifier: str
    title: str | None
    public_summary: str | None
    research_type: str | None
    output_type: str | None
    faculty: str | None
    department: str | None
    authors: list[str]
    research_areas: list[str]
    published_on: date
    full_text: PublicFullTextView


class PublicResearchPage(BaseModel):
    items: list[PublicResearchView]
    total: int
    page: int
    page_size: int


class PublicAreaView(BaseModel):
    name: str
    count: int


class PublicAreaList(BaseModel):
    items: list[PublicAreaView]


class PublicDepartmentView(BaseModel):
    name: str
    count: int


class PublicFacultyView(BaseModel):
    name: str
    count: int
    departments: list[PublicDepartmentView]


class PublicOrganizationView(BaseModel):
    faculties: list[PublicFacultyView]
    other_departments: list[PublicDepartmentView]


def _departments(items: tuple[PublicDepartmentCount, ...]) -> list[PublicDepartmentView]:
    return [PublicDepartmentView(name=item.name, count=item.count) for item in items]


def _view(item: PublicResearch) -> PublicResearchView:
    return PublicResearchView(
        identifier=item.identifier,
        title=item.title,
        public_summary=item.public_summary,
        research_type=item.research_type,
        output_type=item.output_type,
        faculty=item.faculty,
        department=item.department,
        authors=list(item.authors),
        research_areas=list(item.research_areas),
        published_on=item.published_on,
        full_text=PublicFullTextView(
            available=item.full_text.available,
            media_type=item.full_text.media_type,
            available_from=item.full_text.available_from,
        ),
    )


def _not_found() -> ApplicationProblem:
    return ApplicationProblem(404, "not_found", "Resource not found.")


@router.get("/research", response_model=PublicResearchPage)
def search_route(
    engine: EngineDependency,
    response: Response,
    q: Annotated[str | None, Query(max_length=MAX_QUERY_CHARACTERS)] = None,
    author: Annotated[str | None, Query(max_length=200)] = None,
    area: Annotated[str | None, Query(max_length=160)] = None,
    faculty: Annotated[str | None, Query(max_length=200)] = None,
    department: Annotated[str | None, Query(max_length=200)] = None,
    without_faculty: bool = False,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = PAGE_SIZE,
) -> PublicResearchPage:
    response.headers["Cache-Control"] = NO_STORE
    with engine.connect() as connection:
        found = search_public_research(
            connection,
            query=q,
            author=author,
            area=area,
            faculty=faculty,
            department=department,
            without_faculty=without_faculty,
            page=page,
            page_size=page_size,
        )
    return PublicResearchPage(
        items=[_view(item) for item in found.items],
        total=found.total,
        page=found.page,
        page_size=found.page_size,
    )


@router.get("/faculties", response_model=PublicOrganizationView)
def faculties_route(engine: EngineDependency, response: Response) -> PublicOrganizationView:
    """Public records by approved faculty and department names, for the homepage (RM-097)."""
    response.headers["Cache-Control"] = NO_STORE
    with engine.connect() as connection:
        found = public_organization_counts(connection)
    return PublicOrganizationView(
        faculties=[
            PublicFacultyView(
                name=item.name, count=item.count, departments=_departments(item.departments)
            )
            for item in found.faculties
        ],
        other_departments=_departments(found.other_departments),
    )


@router.get("/research-areas", response_model=PublicAreaList)
def areas_route(engine: EngineDependency, response: Response) -> PublicAreaList:
    response.headers["Cache-Control"] = NO_STORE
    with engine.connect() as connection:
        areas = public_research_areas(connection)
    return PublicAreaList(items=[PublicAreaView(name=a.name, count=a.count) for a in areas])


@router.get("/research/{identifier}", response_model=PublicResearchView)
def detail_route(
    identifier: str, engine: EngineDependency, response: Response
) -> PublicResearchView:
    response.headers["Cache-Control"] = NO_STORE
    with engine.connect() as connection:
        item = public_research(connection, identifier)
    if item is None:
        raise _not_found()
    return _view(item)


@router.get(
    "/research/{identifier}/full-text",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/pdf": {}, "application/octet-stream": {}}}},
)
def full_text_route(identifier: str, engine: EngineDependency, store: Store) -> StreamingResponse:
    """The approved file, rechecked against its recorded checksum on every request."""
    with engine.connect() as connection:
        found = public_file(connection, identifier)
    if found is None:
        raise _not_found()
    try:
        path = verified_clean_file(store, found.storage_id, found.sha256)
    except StoredFileIntegrityError as error:
        LOGGER.error(
            "published file failed its integrity check",
            extra={"public_identifier": found.identifier},
        )
        raise ApplicationProblem(
            500,
            "stored_file_integrity_failed",
            "This file failed its integrity check, so it can't be downloaded. "
            "The problem has been logged.",
        ) from error
    digest = base64.b64encode(bytes.fromhex(found.sha256)).decode("ascii")
    extension = _EXTENSIONS.get(found.media_type, "bin")
    chunks: Iterator[bytes] = read_chunks(path)
    return StreamingResponse(
        chunks,
        media_type=found.media_type,
        headers={
            "Content-Length": str(path.stat().st_size),
            # The public identifier, never the private original file name.
            "Content-Disposition": f'attachment; filename="{found.identifier}.{extension}"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'",
            "Cache-Control": NO_STORE,
            "Repr-Digest": f"sha-256=:{digest}:",
        },
    )
