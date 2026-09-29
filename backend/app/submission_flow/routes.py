"""Submitting a deliverable (RM-031), as approved on issue #23.

This is an application-level orchestrator. It owns no tables and uses only the public
contracts of ``research_lifecycle`` and ``documents_submissions``, so neither module
depends on the other: the workflow step and the binding of the exact version it submits
happen in one transaction, and a refusal from either side rolls back both.

The generic transition endpoint refuses submission transitions, so this is the only way
to perform them.

The order of checks: a hidden work or submission is ``404``; then an idempotent retry
(``200``) or a reused key (``409``); then the workflow's own authority (``403``); then
invalid input (``422``); then conflicts with the current state (``409``), including a
version that is not clean or comes from an earlier round.
"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine

from app.documents_submissions.public import (
    SubmissionRuleError,
    bind_version,
    binding_at,
    submission_access,
)
from app.identity.public import Principal, database_engine, require_principal, utc_now
from app.research_lifecycle.contracts import SubmissionStep
from app.research_lifecycle.public import WorkflowRuleError, submit_workflow_step
from app.system.problems import ApplicationProblem

router = APIRouter()

EngineDependency = Annotated[Engine, Depends(database_engine)]
Viewer = Annotated[Principal, Depends(require_principal)]
IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=8, max_length=100, pattern=r"^[!-~]+$")
]
_WORKFLOW_STATUS = {"not_found": 404, "forbidden": 403, "conflict": 409, "invalid": 422}


class SubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The exact version to submit: clean, and uploaded in the current round.
    submission_version_id: UUID
    # The workflow's submission action at the current stage, such as SUBMIT_DRAFT.
    action: str = Field(min_length=1, max_length=60)
    # The revision the caller saw; a stale one conflicts.
    workflow_revision: int = Field(ge=0)
    comment: str | None = Field(default=None, max_length=10000)


class SubmittedView(BaseModel):
    research_work_id: UUID
    submission_id: UUID
    submission_version_id: UUID
    action: str
    # The workflow revision the submission step created.
    workflow_revision: int
    submitted_at: datetime


def _key_reused() -> ApplicationProblem:
    return ApplicationProblem(
        409,
        "idempotency_key_reused",
        "This idempotency key was already used for a different request.",
    )


def _submit(
    connection: Connection,
    principal: Principal,
    submission_id: UUID,
    body: SubmitRequest,
    idempotency_key: str,
) -> tuple[SubmittedView, bool]:
    now = utc_now()
    access = submission_access(connection, principal, submission_id, now=now)

    def evidence(bound_connection: Connection, step: SubmissionStep) -> UUID:
        return bind_version(
            bound_connection,
            submission_id=submission_id,
            submission_version_id=body.submission_version_id,
            step=step,
        )

    step = submit_workflow_step(
        connection,
        principal,
        access.research_work_id,
        action=body.action,
        workflow_revision=body.workflow_revision,
        comment=body.comment,
        idempotency_key=idempotency_key,
        now=now,
        evidence=evidence,
    )
    binding = binding_at(connection, access.research_work_id, step.revision)
    if (
        binding is None
        or binding.submission_id != submission_id
        or binding.submission_version_id != body.submission_version_id
    ):
        # The key recorded another step, or this step with another version.
        raise _key_reused()
    return (
        SubmittedView(
            research_work_id=access.research_work_id,
            submission_id=binding.submission_id,
            submission_version_id=binding.submission_version_id,
            action=binding.action,
            workflow_revision=binding.workflow_revision,
            submitted_at=binding.bound_at,
        ),
        step.created,
    )


@router.post(
    "/submissions/{submission_id}/submit",
    response_model=SubmittedView,
    status_code=status.HTTP_201_CREATED,
)
def submit_route(
    submission_id: UUID,
    body: SubmitRequest,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> SubmittedView:
    """Submit this deliverable: move the workflow on and bind the exact version submitted.

    A retry with the same key and body returns the recorded submission.
    """
    try:
        with engine.begin() as connection:
            view, created = _submit(connection, principal, submission_id, body, idempotency_key)
    except WorkflowRuleError as error:
        raise ApplicationProblem(
            _WORKFLOW_STATUS[error.kind], error.code, error.message, error.details
        ) from error
    except SubmissionRuleError as error:
        raise ApplicationProblem(error.status, error.code, error.message, error.details) from error
    if not created:
        response.status_code = status.HTTP_200_OK
    return view
