from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine

from app.documents_submissions.outputs import (
    ALLOWED_TYPES,
    OutputRuleError,
    OutputType,
    ResearchOutput,
    can_create,
    create_output,
    get_output,
    list_outputs,
    visible_work,
)
from app.identity.public import (
    Principal,
    database_engine,
    display_names,
    require_principal,
    utc_now,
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


class OutputRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_type: OutputType
    # Length rules apply after trimming, with field errors.
    title: str = Field(max_length=1000)
    description: str | None = Field(default=None, max_length=10000)


class PersonView(BaseModel):
    id: UUID
    display_name: str


class OutputView(BaseModel):
    id: UUID
    research_work_id: UUID
    output_type: OutputType
    title: str
    description: str | None
    created_by: PersonView
    created_at: datetime


class OutputList(BaseModel):
    items: list[OutputView]
    # The types this work's research type allows.
    allowed_types: list[OutputType]
    # Whether the caller may add outputs now.
    can_create: bool


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except OutputRuleError as error:
        raise ApplicationProblem(
            _RULE_STATUS[error.kind], error.code, error.message, error.details
        ) from error


def _outputs(connection: Connection, items: list[ResearchOutput]) -> list[OutputView]:
    names = display_names(connection, {item.created_by for item in items})
    return [
        OutputView(
            id=item.id,
            research_work_id=item.research_work_id,
            output_type=item.output_type,
            title=item.title,
            description=item.description,
            created_by=PersonView(id=item.created_by, display_name=names.get(item.created_by, "")),
            created_at=item.created_at,
        )
        for item in items
    ]


@router.get("/research-works/{research_work_id}/outputs", response_model=OutputList)
def outputs_route(
    research_work_id: UUID, principal: Viewer, engine: EngineDependency
) -> OutputList:
    """The work's outputs, newest first, with the types it allows."""
    with _transaction(engine, write=False) as connection:
        access = visible_work(connection, principal, research_work_id, now=utc_now())
        return OutputList(
            items=_outputs(connection, list_outputs(connection, research_work_id)),
            allowed_types=list(ALLOWED_TYPES.get(access.research_type, ())),
            can_create=can_create(access),
        )


@router.post(
    "/research-works/{research_work_id}/outputs",
    response_model=OutputView,
    status_code=status.HTTP_201_CREATED,
)
def create_output_route(
    research_work_id: UUID,
    body: OutputRequest,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> OutputView:
    """Record an output; a retry with the same key returns the recorded one."""
    with _transaction(engine, write=True) as connection:
        output, created = create_output(
            connection,
            principal,
            research_work_id,
            output_type=body.output_type,
            title=body.title,
            description=body.description,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        [view] = _outputs(connection, [output])
    if not created:
        response.status_code = status.HTTP_200_OK
    return view


@router.get("/research-outputs/{output_id}", response_model=OutputView)
def output_route(output_id: UUID, principal: Viewer, engine: EngineDependency) -> OutputView:
    """One output, for anyone who can see its ResearchWork."""
    with _transaction(engine, write=False) as connection:
        output, _ = get_output(connection, principal, output_id, now=utc_now())
        [view] = _outputs(connection, [output])
        return view
