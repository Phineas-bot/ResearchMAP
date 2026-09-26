from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Connection, Engine

from app.identity.public import (
    Capability,
    Principal,
    database_engine,
    require_capability,
    utc_now,
)
from app.organization.public import get_department
from app.research_lifecycle.proposals import (
    Proposal,
    ProposalRuleError,
    ProposalVersion,
    ResearchType,
    RevisionContent,
    create_proposal,
    get_proposal,
    get_version_by_id,
    list_proposals,
    list_versions,
    save_revision,
)
from app.system.problems import ApplicationProblem

router = APIRouter()

EngineDependency = Annotated[Engine, Depends(database_engine)]
Researcher = Annotated[Principal, Depends(require_capability(Capability.WORKSPACE_RESEARCH))]
MAX_KEYWORDS = 10
_RULE_STATUS = {"not_found": 404, "conflict": 409}


class RevisionFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=300)
    abstract: str = Field(default="", max_length=5000)
    keywords: list[str] = Field(default_factory=list[str], max_length=MAX_KEYWORDS)
    methodology_summary: str = Field(default="", max_length=5000)

    @field_validator("keywords")
    @classmethod
    def _clean_keywords(cls, keywords: list[str]) -> list[str]:
        cleaned = [keyword.strip() for keyword in keywords]
        if any(not keyword or len(keyword) > 50 for keyword in cleaned):
            raise ValueError("each keyword must contain 1 to 50 characters")
        if len({keyword.casefold() for keyword in cleaned}) != len(cleaned):
            raise ValueError("keywords must be unique")
        return cleaned

    def content(self) -> RevisionContent:
        return RevisionContent(
            title=self.title,
            abstract=self.abstract,
            keywords=tuple(self.keywords),
            methodology_summary=self.methodology_summary,
        )


class CreateProposalRequest(RevisionFields):
    research_type: ResearchType


class SaveRevisionRequest(RevisionFields):
    base_version_number: int = Field(ge=1)


class DepartmentView(BaseModel):
    id: UUID
    code: str
    name: str


class RevisionView(BaseModel):
    id: UUID
    proposal_id: UUID
    version_number: int
    title: str
    abstract: str
    keywords: list[str]
    methodology_summary: str
    created_by: UUID
    created_at: datetime


class RevisionSummary(BaseModel):
    id: UUID
    version_number: int
    title: str
    created_at: datetime


class ProposalSummary(BaseModel):
    id: UUID
    title: str
    research_type: ResearchType
    status: Literal["draft"]
    department: DepartmentView
    current_version_number: int
    created_at: datetime
    updated_at: datetime


class ProposalDetail(ProposalSummary):
    current_revision: RevisionView
    revisions: list[RevisionSummary]


class ProposalPage(BaseModel):
    items: list[ProposalSummary]
    page: int
    page_size: int
    total: int


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except ProposalRuleError as error:
        raise ApplicationProblem(_RULE_STATUS[error.kind], error.code, error.message) from error


def _department(connection: Connection, department_id: UUID) -> DepartmentView:
    department = get_department(connection, department_id)
    assert department is not None
    return DepartmentView(id=department.id, code=department.code, name=department.name)


def _revision(version: ProposalVersion) -> RevisionView:
    return RevisionView(
        id=version.id,
        proposal_id=version.proposal_id,
        version_number=version.version_number,
        title=version.content.title,
        abstract=version.content.abstract,
        keywords=list(version.content.keywords),
        methodology_summary=version.content.methodology_summary,
        created_by=version.created_by,
        created_at=version.created_at,
    )


def _summary(connection: Connection, proposal: Proposal) -> ProposalSummary:
    return ProposalSummary(
        id=proposal.id,
        title=proposal.title,
        research_type=cast(ResearchType, proposal.research_type),
        status="draft",
        department=_department(connection, proposal.department_id),
        current_version_number=proposal.current_version_number,
        created_at=proposal.created_at,
        updated_at=proposal.updated_at,
    )


def _detail(connection: Connection, proposal: Proposal) -> ProposalDetail:
    versions = list_versions(connection, proposal)
    current = next(v for v in versions if v.id == proposal.current_version_id)
    return ProposalDetail(
        **_summary(connection, proposal).model_dump(),
        current_revision=_revision(current),
        revisions=[
            RevisionSummary(
                id=version.id,
                version_number=version.version_number,
                title=version.content.title,
                created_at=version.created_at,
            )
            for version in versions
        ],
    )


@router.get("/proposals", response_model=ProposalPage)
def list_route(
    principal: Researcher,
    engine: EngineDependency,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ProposalPage:
    with _transaction(engine, write=False) as connection:
        items, total = list_proposals(
            connection, principal, offset=(page - 1) * page_size, limit=page_size
        )
        return ProposalPage(
            items=[_summary(connection, item) for item in items],
            page=page,
            page_size=page_size,
            total=total,
        )


@router.post("/proposals", response_model=ProposalDetail, status_code=status.HTTP_201_CREATED)
def create_route(
    body: CreateProposalRequest, principal: Researcher, engine: EngineDependency
) -> ProposalDetail:
    with _transaction(engine, write=True) as connection:
        proposal_id = create_proposal(
            connection,
            principal,
            research_type=body.research_type,
            content=body.content(),
            now=utc_now(),
        )
        return _detail(connection, get_proposal(connection, principal, proposal_id))


@router.get("/proposals/{proposal_id}", response_model=ProposalDetail)
def detail_route(
    proposal_id: UUID, principal: Researcher, engine: EngineDependency
) -> ProposalDetail:
    with _transaction(engine, write=False) as connection:
        return _detail(connection, get_proposal(connection, principal, proposal_id))


@router.post(
    "/proposals/{proposal_id}/versions",
    response_model=ProposalDetail,
    status_code=status.HTTP_201_CREATED,
)
def save_revision_route(
    proposal_id: UUID,
    body: SaveRevisionRequest,
    principal: Researcher,
    engine: EngineDependency,
) -> ProposalDetail:
    with _transaction(engine, write=True) as connection:
        save_revision(
            connection,
            principal,
            proposal_id,
            base_version_number=body.base_version_number,
            content=body.content(),
            now=utc_now(),
        )
        return _detail(connection, get_proposal(connection, principal, proposal_id))


@router.get("/proposal-versions/{version_id}", response_model=RevisionView)
def revision_route(
    version_id: UUID, principal: Researcher, engine: EngineDependency
) -> RevisionView:
    with _transaction(engine, write=False) as connection:
        return _revision(get_version_by_id(connection, principal, version_id))
