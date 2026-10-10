"""Research classification of a ResearchWork: propose, withdraw, verify, reject (RM-096, RM-101)."""

from collections.abc import Generator, Iterable
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine

from app.identity.public import (
    Principal,
    database_engine,
    display_names,
    require_principal,
    utc_now,
)
from app.research_knowledge.classification import (
    ClassificationRuleError,
    Decision,
    Entry,
    Kind,
    TermOption,
    decide,
    propose,
    withdraw,
    work_classifications,
)
from app.system.problems import ApplicationProblem

router = APIRouter()

EngineDependency = Annotated[Engine, Depends(database_engine)]
Viewer = Annotated[Principal, Depends(require_principal)]


class PersonView(BaseModel):
    id: UUID
    display_name: str


class TermView(BaseModel):
    id: UUID
    code: str
    name: str
    active: bool


class EntryView(BaseModel):
    id: UUID
    kind: Kind
    term: TermView
    state: Literal["UNVERIFIED", "VERIFIED", "REJECTED"]
    source_type: str
    proposed_by: PersonView | None
    proposed_at: datetime
    decided_by: PersonView | None
    decided_at: datetime | None
    note: str | None


class OptionView(BaseModel):
    id: UUID
    name: str


class OptionsView(BaseModel):
    research_areas: list[OptionView]
    technologies: list[OptionView]


class ClassificationsView(BaseModel):
    research_work_id: UUID
    research_areas: list[EntryView]
    technologies: list[EntryView]
    can_propose: bool
    # Whether the caller may verify or reject research areas (only the assigned supervisor).
    can_decide: bool
    # No eligible supervisor is assigned yet, so research areas wait for one (RM-101).
    awaiting_supervisor: bool
    # Active terms a researcher may propose; empty lists for anyone else.
    options: OptionsView


class ProposeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Kind
    term_id: UUID


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Decision
    note: str | None = Field(default=None, max_length=500)


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except ClassificationRuleError as error:
        raise ApplicationProblem(error.status, error.code, error.message) from error


def _people(connection: Connection, entries: Iterable[Entry]) -> dict[UUID, PersonView]:
    wanted = {
        person
        for entry in entries
        for person in (entry.proposed_by, entry.decided_by)
        if person is not None
    }
    names = display_names(connection, wanted)
    return {user: PersonView(id=user, display_name=names.get(user, "")) for user in wanted}


def _view(entry: Entry, people: dict[UUID, PersonView]) -> EntryView:
    return EntryView(
        id=entry.id,
        kind=entry.kind,
        term=TermView(
            id=entry.term_id, code=entry.term_code, name=entry.term_name, active=entry.term_active
        ),
        state=entry.state,
        source_type=entry.source_type,
        proposed_by=None if entry.proposed_by is None else people[entry.proposed_by],
        proposed_at=entry.proposed_at,
        decided_by=None if entry.decided_by is None else people[entry.decided_by],
        decided_at=entry.decided_at,
        note=entry.note,
    )


def _options(options: Iterable[TermOption]) -> list[OptionView]:
    return [OptionView(id=option.id, name=option.name) for option in options]


@router.get(
    "/research-works/{research_work_id}/classifications", response_model=ClassificationsView
)
def classifications_route(
    research_work_id: UUID, principal: Viewer, engine: EngineDependency
) -> ClassificationsView:
    """The work's research areas and technologies, decided or not, and what the caller may do."""
    with _transaction(engine, write=False) as connection:
        found = work_classifications(connection, principal, research_work_id, now=utc_now())
        people = _people(connection, [*found.research_areas, *found.technologies])
    return ClassificationsView(
        research_work_id=research_work_id,
        research_areas=[_view(entry, people) for entry in found.research_areas],
        technologies=[_view(entry, people) for entry in found.technologies],
        can_propose=found.can_propose,
        can_decide=found.can_decide,
        awaiting_supervisor=found.awaiting_supervisor,
        options=OptionsView(
            research_areas=_options(found.area_options),
            technologies=_options(found.technology_options),
        ),
    )


@router.post(
    "/research-works/{research_work_id}/classifications",
    response_model=EntryView,
    status_code=status.HTTP_201_CREATED,
)
def propose_route(
    research_work_id: UUID, body: ProposeRequest, principal: Viewer, engine: EngineDependency
) -> EntryView:
    """A researcher proposes an active term. A technology is verified at once; a research
    area waits for the work's supervisor."""
    with _transaction(engine, write=True) as connection:
        entry = propose(
            connection, principal, research_work_id, body.kind, body.term_id, now=utc_now()
        )
        return _view(entry, _people(connection, [entry]))


@router.delete(
    "/research-works/{research_work_id}/classifications/{kind}/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def withdraw_route(
    research_work_id: UUID,
    kind: Kind,
    entry_id: UUID,
    principal: Viewer,
    engine: EngineDependency,
) -> Response:
    with _transaction(engine, write=True) as connection:
        withdraw(connection, principal, research_work_id, kind, entry_id, now=utc_now())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/research-works/{research_work_id}/classifications/{kind}/{entry_id}/decision",
    response_model=EntryView,
)
def decide_route(
    research_work_id: UUID,
    kind: Kind,
    entry_id: UUID,
    body: DecisionRequest,
    principal: Viewer,
    engine: EngineDependency,
) -> EntryView:
    """The assigned supervisor verifies or rejects a research area, or reverses that."""
    with _transaction(engine, write=True) as connection:
        entry = decide(
            connection,
            principal,
            research_work_id,
            kind,
            entry_id,
            decision=body.decision,
            note=body.note,
            now=utc_now(),
        )
        return _view(entry, _people(connection, [entry]))
