from collections.abc import Generator, Mapping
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
    display_names,
    require_any_capability,
    require_capability,
    utc_now,
)
from app.organization.public import get_department, get_semester
from app.research_lifecycle.filters import parse_semester
from app.research_lifecycle.proposals import (
    Proposal,
    ProposalRuleError,
    ProposalVersion,
    ResearchType,
    RevisionContent,
    audience,
    change_semester,
    create_proposal,
    get_proposal,
    get_version_by_id,
    list_proposals,
    list_versions,
    save_revision,
    submit_proposal,
    versions_by_id,
)
from app.research_lifecycle.research_works import research_work_for
from app.system.problems import ApplicationProblem

router = APIRouter()

EngineDependency = Annotated[Engine, Depends(database_engine)]
Researcher = Annotated[Principal, Depends(require_capability(Capability.WORKSPACE_RESEARCH))]
# Researchers read their own proposals; Department Coordinators read submitted ones.
ProposalReader = Annotated[
    Principal,
    Depends(require_any_capability(Capability.WORKSPACE_RESEARCH, Capability.WORKSPACE_DEPARTMENT)),
]
MAX_KEYWORDS = 10
_RULE_STATUS = {"not_found": 404, "conflict": 409, "invalid": 422}
ProposalStatus = Literal["draft", "submitted", "revision_requested", "approved", "rejected"]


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
    # RM-105: when the work is carried out; a current or upcoming active semester.
    semester_id: UUID


class ChangeSemesterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    semester_id: UUID


class SemesterSummary(BaseModel):
    id: UUID
    name: str
    academic_period_code: str


class SaveRevisionRequest(RevisionFields):
    base_version_number: int = Field(ge=1)
    # RM-105: move the proposal to another semester in the same transaction, so a save
    # either keeps both changes or neither.
    semester_id: UUID | None = None


class SubmitProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_version_number: int = Field(ge=1)


class DepartmentView(BaseModel):
    id: UUID
    code: str
    name: str


class PersonView(BaseModel):
    id: UUID
    display_name: str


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
    status: ProposalStatus
    department: DepartmentView
    owner: PersonView
    current_version_number: int
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None
    submitted_version_number: int | None
    # When an approval or rejection ended the proposal.
    decided_at: datetime | None
    # RM-105: None for proposals made before semesters existed.
    semester: SemesterSummary | None = None


class ResearchWorkSummary(BaseModel):
    id: UUID
    title: str
    status: str
    proposal_version_id: UUID
    created_at: datetime


class ProposalDetail(ProposalSummary):
    current_revision: RevisionView
    revisions: list[RevisionSummary]
    # The ResearchWork an approval created, built from the approved revision.
    research_work: ResearchWorkSummary | None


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
        raise ApplicationProblem(
            _RULE_STATUS[error.kind], error.code, error.message, error.details
        ) from error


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


def _summary(
    connection: Connection,
    principal: Principal,
    proposal: Proposal,
    *,
    submitted: ProposalVersion | None,
    names: Mapping[UUID, str],
) -> ProposalSummary:
    title = proposal.title
    current_version_number = proposal.current_version_number
    updated_at = proposal.updated_at
    if audience(principal, proposal) == "coordinator":
        # Coordinators see the submitted revision, never the owner's later working state.
        assert submitted is not None and proposal.submitted_at is not None
        title = submitted.content.title
        current_version_number = submitted.version_number
        updated_at = proposal.submitted_at
    return ProposalSummary(
        id=proposal.id,
        title=title,
        research_type=cast(ResearchType, proposal.research_type),
        status=cast(ProposalStatus, proposal.status),
        department=_department(connection, proposal.department_id),
        owner=PersonView(
            id=proposal.owner_user_id, display_name=names.get(proposal.owner_user_id, "")
        ),
        current_version_number=current_version_number,
        created_at=proposal.created_at,
        updated_at=updated_at,
        submitted_at=proposal.submitted_at,
        submitted_version_number=None if submitted is None else submitted.version_number,
        semester=semester_summary(connection, proposal.semester_id),
        decided_at=proposal.decided_at,
    )


def _detail(connection: Connection, principal: Principal, proposal: Proposal) -> ProposalDetail:
    versions = list_versions(connection, principal, proposal)
    by_id = {version.id: version for version in versions}
    submitted = (
        None if proposal.submitted_version_id is None else by_id[proposal.submitted_version_id]
    )
    current = (
        submitted
        if audience(principal, proposal) == "coordinator" and submitted is not None
        else by_id[proposal.current_version_id]
    )
    names = display_names(connection, [proposal.owner_user_id])
    work = research_work_for(connection, proposal.id)
    # Found through its proposal, so it is a PROPOSAL-origin work and names its revision.
    assert work is None or work.proposal_version_id is not None
    return ProposalDetail(
        **_summary(connection, principal, proposal, submitted=submitted, names=names).model_dump(),
        research_work=None
        if work is None
        else ResearchWorkSummary(
            id=work.id,
            title=work.title,
            status=work.status,
            proposal_version_id=cast(UUID, work.proposal_version_id),
            created_at=work.created_at,
        ),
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
    principal: ProposalReader,
    engine: EngineDependency,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    status: Annotated[list[ProposalStatus] | None, Query()] = None,
    research_type: ResearchType | None = None,
    semester: Annotated[str | None, Query(max_length=36)] = None,
) -> ProposalPage:
    with _transaction(engine, write=False) as connection:
        items, total = list_proposals(
            connection,
            principal,
            offset=(page - 1) * page_size,
            limit=page_size,
            statuses=status,
            research_type=research_type,
            semester=parse_semester(semester),
        )
        submitted = versions_by_id(
            connection,
            [item.submitted_version_id for item in items if item.submitted_version_id],
        )
        names = display_names(connection, [item.owner_user_id for item in items])
        return ProposalPage(
            items=[
                _summary(
                    connection,
                    principal,
                    item,
                    submitted=(
                        None
                        if item.submitted_version_id is None
                        else submitted[item.submitted_version_id]
                    ),
                    names=names,
                )
                for item in items
            ],
            page=page,
            page_size=page_size,
            total=total,
        )


@router.post("/proposals", response_model=ProposalDetail, status_code=status.HTTP_201_CREATED)
def create_route(
    body: CreateProposalRequest, principal: Researcher, engine: EngineDependency
) -> ProposalDetail:
    with _transaction(engine, write=True) as connection:
        now = utc_now()
        _require_selectable_semester(connection, body.semester_id, now=now)
        proposal_id = create_proposal(
            connection,
            principal,
            research_type=body.research_type,
            content=body.content(),
            now=now,
            semester_id=body.semester_id,
        )
        return _detail(connection, principal, get_proposal(connection, principal, proposal_id))


def _require_selectable_semester(
    connection: Connection, semester_id: UUID, *, now: datetime
) -> None:
    semester = get_semester(connection, semester_id)
    if semester is None or not semester.selectable(now.date()):
        raise ApplicationProblem(
            422,
            "validation_failed",
            "Choose a current or upcoming semester.",
            {
                "field_errors": [
                    {
                        "field": "body.semester_id",
                        "message": "Choose a current or upcoming semester.",
                    }
                ]
            },
        )


def semester_summary(connection: Connection, semester_id: UUID | None) -> SemesterSummary | None:
    if semester_id is None:
        return None
    semester = get_semester(connection, semester_id)
    if semester is None:
        return None
    return SemesterSummary(
        id=semester.id, name=semester.name, academic_period_code=semester.academic_period_code
    )


@router.put("/proposals/{proposal_id}/semester", response_model=ProposalDetail)
def change_semester_route(
    proposal_id: UUID,
    body: ChangeSemesterRequest,
    principal: Researcher,
    engine: EngineDependency,
) -> ProposalDetail:
    """RM-105: move a draft, or a proposal returned for revision, to another semester."""
    with _transaction(engine, write=True) as connection:
        now = utc_now()
        _require_selectable_semester(connection, body.semester_id, now=now)
        change_semester(connection, principal, proposal_id, semester_id=body.semester_id, now=now)
        return _detail(connection, principal, get_proposal(connection, principal, proposal_id))


@router.get("/proposals/{proposal_id}", response_model=ProposalDetail)
def detail_route(
    proposal_id: UUID, principal: ProposalReader, engine: EngineDependency
) -> ProposalDetail:
    with _transaction(engine, write=False) as connection:
        return _detail(connection, principal, get_proposal(connection, principal, proposal_id))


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
    now = utc_now()
    with _transaction(engine, write=True) as connection:
        moving = (
            body.semester_id is not None
            and body.semester_id != get_proposal(connection, principal, proposal_id).semester_id
        )
        try:
            save_revision(
                connection,
                principal,
                proposal_id,
                base_version_number=body.base_version_number,
                content=body.content(),
                now=now,
            )
        except ProposalRuleError as error:
            # Moving to another semester is a change on its own: it saves no revision.
            if not (moving and error.code == "revision_unchanged"):
                raise
        if moving and body.semester_id is not None:
            _require_selectable_semester(connection, body.semester_id, now=now)
            change_semester(
                connection, principal, proposal_id, semester_id=body.semester_id, now=now
            )
        return _detail(connection, principal, get_proposal(connection, principal, proposal_id))


@router.post("/proposals/{proposal_id}/submit", response_model=ProposalDetail)
def submit_route(
    proposal_id: UUID,
    body: SubmitProposalRequest,
    principal: Researcher,
    engine: EngineDependency,
) -> ProposalDetail:
    with _transaction(engine, write=True) as connection:
        submit_proposal(
            connection,
            principal,
            proposal_id,
            base_version_number=body.base_version_number,
            now=utc_now(),
        )
        return _detail(connection, principal, get_proposal(connection, principal, proposal_id))


@router.get("/proposal-versions/{version_id}", response_model=RevisionView)
def revision_route(
    version_id: UUID, principal: ProposalReader, engine: EngineDependency
) -> RevisionView:
    with _transaction(engine, write=False) as connection:
        return _revision(get_version_by_id(connection, principal, version_id))
