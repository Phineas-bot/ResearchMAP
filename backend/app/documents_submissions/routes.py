from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal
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
from app.documents_submissions.requirements import (
    RequirementState,
    SubmissionStatus,
    deliverables,
    submission_work,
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


class RequirementView(BaseModel):
    code: str
    label: str


class StageView(BaseModel):
    code: str
    name: str


class SubmissionView(BaseModel):
    id: UUID
    research_work_id: UUID
    requirement: RequirementView
    stage: StageView
    state: RequirementState
    # When the workflow last left the stage through its submit transition. No file is
    # attached before uploads exist (RM-031).
    submitted_at: datetime | None
    # The review stage whose correction request reopened it.
    corrections_from: str | None
    # The deliverable the researcher should work on next.
    is_next: bool
    file_attached: Literal[False]


class SubmissionList(BaseModel):
    # False until the worker has created the work's submissions.
    prepared: bool
    items: list[SubmissionView]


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


def _submission(item: SubmissionStatus) -> SubmissionView:
    return SubmissionView(
        id=item.id,
        research_work_id=item.research_work_id,
        requirement=RequirementView(code=item.requirement.code, label=item.requirement.label),
        stage=StageView(code=item.requirement.stage_code, name=item.stage_name),
        state=item.state,
        submitted_at=item.submitted_at,
        corrections_from=item.corrections_from,
        is_next=item.is_next,
        file_attached=False,
    )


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


@router.get("/research-works/{research_work_id}/submissions", response_model=SubmissionList)
def submissions_route(
    research_work_id: UUID, principal: Viewer, engine: EngineDependency
) -> SubmissionList:
    """The submissions the work's pinned workflow requires, with their states."""
    with _transaction(engine, write=False) as connection:
        visible_work(connection, principal, research_work_id, now=utc_now())
        found = deliverables(connection, research_work_id)
        return SubmissionList(
            prepared=found.prepared, items=[_submission(item) for item in found.items]
        )


@router.get("/submissions/{submission_id}", response_model=SubmissionView)
def submission_route(
    submission_id: UUID, principal: Viewer, engine: EngineDependency
) -> SubmissionView:
    """One submission and its state, for anyone who can see its ResearchWork."""
    with _transaction(engine, write=False) as connection:
        research_work_id = submission_work(connection, submission_id)
        if research_work_id is None:
            raise OutputRuleError("not_found", "not_found", "Resource not found.")
        visible_work(connection, principal, research_work_id, now=utc_now())
        found = deliverables(connection, research_work_id)
        return _submission(next(item for item in found.items if item.id == submission_id))
