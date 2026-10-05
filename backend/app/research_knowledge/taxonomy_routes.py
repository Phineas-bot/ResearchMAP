"""Research Administrator curation of research areas and technologies (RM-095)."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine

from app.identity.public import (
    Capability,
    Principal,
    database_engine,
    require_capability,
    utc_now,
)
from app.research_knowledge.taxonomy import (
    Kind,
    TaxonomyRuleError,
    TaxonomyTerm,
    create_term,
    list_terms,
    update_term,
)
from app.system.problems import ApplicationProblem

router = APIRouter(prefix="/admin/taxonomy")

EngineDependency = Annotated[Engine, Depends(database_engine)]
Curator = Annotated[
    Principal, Depends(require_capability(Capability.WORKSPACE_RESEARCH_ADMINISTRATION))
]


class TermView(BaseModel):
    id: UUID
    code: str
    name: str
    active: bool
    created_at: datetime
    verified_works: int


class TermList(BaseModel):
    items: list[TermView]


class CreateTermRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)


class UpdateTermRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    active: bool | None = None


def _view(term: TaxonomyTerm) -> TermView:
    return TermView(
        id=term.id,
        code=term.code,
        name=term.name,
        active=term.active,
        created_at=term.created_at,
        verified_works=term.verified_works,
    )


@contextmanager
def _transaction(engine: Engine) -> Generator[Connection]:
    try:
        with engine.begin() as connection:
            yield connection
    except TaxonomyRuleError as error:
        raise ApplicationProblem(error.status, error.code, error.message) from error


@router.get("/{kind}", response_model=TermList)
def list_route(kind: Kind, _curator: Curator, engine: EngineDependency) -> TermList:
    with engine.connect() as connection:
        return TermList(items=[_view(term) for term in list_terms(connection, kind)])


@router.post("/{kind}", response_model=TermView, status_code=status.HTTP_201_CREATED)
def create_route(
    kind: Kind, body: CreateTermRequest, curator: Curator, engine: EngineDependency
) -> TermView:
    with _transaction(engine) as connection:
        return _view(create_term(connection, curator, kind, name=body.name, now=utc_now()))


@router.patch("/{kind}/{term_id}", response_model=TermView)
def update_route(
    kind: Kind,
    term_id: UUID,
    body: UpdateTermRequest,
    curator: Curator,
    engine: EngineDependency,
) -> TermView:
    with _transaction(engine) as connection:
        return _view(
            update_term(
                connection,
                curator,
                kind,
                term_id,
                name=body.name,
                active=body.active,
                now=utc_now(),
            )
        )
