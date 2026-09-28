from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine

from app.identity.public import Principal, database_engine, require_principal, utc_now
from app.research_lifecycle.access import GOVERNANCE
from app.research_lifecycle.team import Assignment, Participant
from app.research_lifecycle.team_service import (
    CandidateFor,
    TeamChange,
    TeamContext,
    TeamRuleError,
    add_participant,
    assign,
    candidates,
    end_assignment,
    end_participant,
    people_names,
    team_context,
)
from app.system.problems import ApplicationProblem

router = APIRouter()

EngineDependency = Annotated[Engine, Depends(database_engine)]
# Any signed-in principal may call; the service conceals work the caller may not see.
Viewer = Annotated[Principal, Depends(require_principal)]
IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=8, max_length=100, pattern=r"^[!-~]+$")
]
_RULE_STATUS = {"not_found": 404, "forbidden": 403, "conflict": 409, "invalid": 422}


class TeamCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The team revision the request was based on.
    team_revision: int = Field(ge=0)


class AssignRequest(TeamCommand):
    role: Literal["supervisor", "examiner"]
    user_id: UUID
    # Replace this active assignment in the same transaction; needs a reason.
    replaces_id: UUID | None = None
    reason: str | None = Field(default=None, max_length=10000)


class EndRequest(TeamCommand):
    # The 10 to 2,000-character rule is checked after trimming, with a field error.
    reason: str | None = Field(default=None, max_length=10000)


class AddParticipantRequest(TeamCommand):
    user_id: UUID


class PersonRef(BaseModel):
    id: UUID
    display_name: str


class ParticipantView(BaseModel):
    id: UUID
    contribution_role: Literal["lead", "co_researcher"]
    person: PersonRef
    started_at: datetime
    # Null for the system-managed lead researcher.
    added_by: PersonRef | None
    ended_at: datetime | None
    ended_by: PersonRef | None
    # Shown to the department's coordinators and the faculty's administrators only.
    end_reason: str | None


class AssignmentView(BaseModel):
    id: UUID
    role: Literal["supervisor", "examiner"]
    person: PersonRef
    started_at: datetime
    assigned_by: PersonRef
    replaces_id: UUID | None
    ended_at: datetime | None
    ended_by: PersonRef | None
    end_reason: str | None
    # For active assignments, shown to governance: whether the holder still has the role.
    eligible: bool | None


class ParticipantList(BaseModel):
    team_revision: int
    items: list[ParticipantView]


class AssignmentList(BaseModel):
    team_revision: int
    items: list[AssignmentView]


class TeamView(BaseModel):
    research_work_id: UUID
    team_revision: int
    # Whether the caller may change the team.
    can_manage: bool
    participants: list[ParticipantView]
    assignments: list[AssignmentView]


class AssignmentChange(BaseModel):
    team_revision: int
    assignment: AssignmentView
    replaced: AssignmentView | None


class ParticipantChange(BaseModel):
    team_revision: int
    participant: ParticipantView


class Candidate(BaseModel):
    id: UUID
    display_name: str


class CandidatePage(BaseModel):
    items: list[Candidate]
    page: int
    page_size: int
    total: int


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except TeamRuleError as error:
        raise ApplicationProblem(
            _RULE_STATUS[error.kind], error.code, error.message, error.details
        ) from error


class _Views:
    """Turns team records into responses for one caller."""

    def __init__(self, connection: Connection, context: TeamContext) -> None:
        self.names = people_names(connection, context.team)
        self.governing = context.audience in GOVERNANCE
        self.team = context.team

    def person(self, user_id: UUID | None) -> PersonRef | None:
        if user_id is None:
            return None
        return PersonRef(id=user_id, display_name=self.names.get(user_id, ""))

    def participant(self, item: Participant) -> ParticipantView:
        person = self.person(item.user_id)
        assert person is not None
        return ParticipantView(
            id=item.id,
            contribution_role=item.contribution_role,
            person=person,
            started_at=item.started_at,
            added_by=self.person(item.added_by),
            ended_at=item.ended_at,
            ended_by=self.person(item.ended_by),
            end_reason=item.end_reason if self.governing else None,
        )

    def assignment(self, item: Assignment) -> AssignmentView:
        person, assigned_by = self.person(item.user_id), self.person(item.assigned_by)
        assert person is not None and assigned_by is not None
        return AssignmentView(
            id=item.id,
            role=item.role,
            person=person,
            started_at=item.started_at,
            assigned_by=assigned_by,
            replaces_id=item.replaces_id,
            ended_at=item.ended_at,
            ended_by=self.person(item.ended_by),
            end_reason=item.end_reason if self.governing else None,
            eligible=(item.id not in self.team.ineligible)
            if self.governing and item.ended_at is None
            else None,
        )

    def assignment_by_id(self, assignment_id: UUID | None) -> AssignmentView | None:
        found = next((item for item in self.team.assignments if item.id == assignment_id), None)
        return None if found is None else self.assignment(found)

    def participant_by_id(self, participant_id: UUID) -> ParticipantView:
        found = next(item for item in self.team.participants if item.id == participant_id)
        return self.participant(found)


def _context(connection: Connection, principal: Principal, research_work_id: UUID) -> _Views:
    return _Views(connection, team_context(connection, principal, research_work_id, now=utc_now()))


@router.get("/research-works/{research_work_id}/team", response_model=TeamView)
def team_route(research_work_id: UUID, principal: Viewer, engine: EngineDependency) -> TeamView:
    """Participants and assignments, current and past, in one projection."""
    with _transaction(engine, write=False) as connection:
        context = team_context(connection, principal, research_work_id, now=utc_now())
        views = _Views(connection, context)
        return TeamView(
            research_work_id=context.work.id,
            team_revision=context.work.team_revision,
            can_manage=context.audience == "department_coordinator"
            and context.work.status == "active",
            participants=[views.participant(item) for item in context.team.participants],
            assignments=[views.assignment(item) for item in context.team.assignments],
        )


@router.get("/research-works/{research_work_id}/participants", response_model=ParticipantList)
def participants_route(
    research_work_id: UUID, principal: Viewer, engine: EngineDependency
) -> ParticipantList:
    """Everyone who took part in the work, oldest first, including ended participations."""
    with _transaction(engine, write=False) as connection:
        context = team_context(connection, principal, research_work_id, now=utc_now())
        views = _Views(connection, context)
        return ParticipantList(
            team_revision=context.work.team_revision,
            items=[views.participant(item) for item in context.team.participants],
        )


@router.get("/research-works/{research_work_id}/assignments", response_model=AssignmentList)
def assignments_route(
    research_work_id: UUID, principal: Viewer, engine: EngineDependency
) -> AssignmentList:
    """Supervisor and examiner assignments, oldest first, including ended ones."""
    with _transaction(engine, write=False) as connection:
        context = team_context(connection, principal, research_work_id, now=utc_now())
        views = _Views(connection, context)
        return AssignmentList(
            team_revision=context.work.team_revision,
            items=[views.assignment(item) for item in context.team.assignments],
        )


@router.get("/research-works/{research_work_id}/candidates", response_model=CandidatePage)
def candidates_route(
    research_work_id: UUID,
    principal: Viewer,
    engine: EngineDependency,
    position: Annotated[CandidateFor, Query(alias="for")],
    q: Annotated[str, Query(max_length=100)] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
) -> CandidatePage:
    """People the coordinator may add in this position, by name: an ID and a name only."""
    with _transaction(engine, write=False) as connection:
        items, total = candidates(
            connection,
            principal,
            research_work_id,
            position=position,
            search=q,
            page=page,
            page_size=page_size,
            now=utc_now(),
        )
    return CandidatePage(
        items=[Candidate(id=user_id, display_name=name) for user_id, name in items],
        page=page,
        page_size=page_size,
        total=total,
    )


def _assignment_change(
    connection: Connection, principal: Principal, research_work_id: UUID, change: TeamChange
) -> AssignmentChange:
    views = _context(connection, principal, research_work_id)
    assignment = views.assignment_by_id(change.result_id)
    assert assignment is not None
    return AssignmentChange(
        team_revision=change.team_revision,
        assignment=assignment,
        replaced=views.assignment_by_id(change.replaced_id),
    )


def _status(response: Response, change: TeamChange) -> None:
    if not change.created:
        response.status_code = status.HTTP_200_OK


@router.post(
    "/research-works/{research_work_id}/assignments",
    response_model=AssignmentChange,
    status_code=status.HTTP_201_CREATED,
)
def assign_route(
    research_work_id: UUID,
    body: AssignRequest,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> AssignmentChange:
    """Assign a supervisor or examiner, or replace the current one in one transaction."""
    with _transaction(engine, write=True) as connection:
        change = assign(
            connection,
            principal,
            research_work_id,
            role=body.role,
            user_id=body.user_id,
            replaces_id=body.replaces_id,
            reason=body.reason,
            team_revision=body.team_revision,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        result = _assignment_change(connection, principal, research_work_id, change)
    _status(response, change)
    return result


@router.post(
    "/research-works/{research_work_id}/assignments/{assignment_id}/end",
    response_model=AssignmentChange,
)
def end_assignment_route(
    research_work_id: UUID,
    assignment_id: UUID,
    body: EndRequest,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
) -> AssignmentChange:
    """End an assignment with a reason; it stays in the history."""
    with _transaction(engine, write=True) as connection:
        change = end_assignment(
            connection,
            principal,
            research_work_id,
            assignment_id,
            reason=body.reason,
            team_revision=body.team_revision,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        return _assignment_change(connection, principal, research_work_id, change)


@router.post(
    "/research-works/{research_work_id}/participants",
    response_model=ParticipantChange,
    status_code=status.HTTP_201_CREATED,
)
def add_participant_route(
    research_work_id: UUID,
    body: AddParticipantRequest,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> ParticipantChange:
    """Add a co-researcher."""
    with _transaction(engine, write=True) as connection:
        change = add_participant(
            connection,
            principal,
            research_work_id,
            user_id=body.user_id,
            team_revision=body.team_revision,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        views = _context(connection, principal, research_work_id)
        result = ParticipantChange(
            team_revision=change.team_revision,
            participant=views.participant_by_id(change.result_id),
        )
    _status(response, change)
    return result


@router.post(
    "/research-works/{research_work_id}/participants/{participant_id}/end",
    response_model=ParticipantChange,
)
def end_participant_route(
    research_work_id: UUID,
    participant_id: UUID,
    body: EndRequest,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
) -> ParticipantChange:
    """End a co-researcher's participation with a reason; it stays in the history."""
    with _transaction(engine, write=True) as connection:
        change = end_participant(
            connection,
            principal,
            research_work_id,
            participant_id,
            reason=body.reason,
            team_revision=body.team_revision,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        views = _context(connection, principal, research_work_id)
        return ParticipantChange(
            team_revision=change.team_revision,
            participant=views.participant_by_id(change.result_id),
        )
