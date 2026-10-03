from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine

from app.identity.public import (
    Capability,
    Principal,
    database_engine,
    require_any_capability,
    utc_now,
)
from app.research_lifecycle.public import ResearchWork
from app.review_supervision.decisions import (
    Decision,
    DecisionRuleError,
    list_decisions,
    record_decision,
)
from app.system.problems import ApplicationProblem

router = APIRouter()

EngineDependency = Annotated[Engine, Depends(database_engine)]
# Any proposal reader may call; the service conceals or refuses per proposal.
ProposalReader = Annotated[
    Principal,
    Depends(require_any_capability(Capability.WORKSPACE_RESEARCH, Capability.WORKSPACE_DEPARTMENT)),
]
_RULE_STATUS = {"not_found": 404, "forbidden": 403, "conflict": 409, "invalid": 422}
OutcomeName = Literal["approve", "request_revision", "reject"]


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: OutcomeName
    # The 2,000-character rule is checked after trimming, with a field error.
    rationale: str | None = Field(default=None, max_length=10000)


class PersonView(BaseModel):
    id: UUID
    display_name: str


class ResearchWorkView(BaseModel):
    id: UUID
    title: str
    research_type: str
    status: str
    proposal_version_id: UUID
    created_at: datetime


class DecisionView(BaseModel):
    id: UUID
    proposal_id: UUID
    version_id: UUID
    version_number: int
    decision: OutcomeName
    rationale: str | None
    decided_by: PersonView
    decided_by_role: str
    previous_status: str
    next_status: str
    policy_version: str
    decided_at: datetime
    research_work: ResearchWorkView | None


class DecisionList(BaseModel):
    items: list[DecisionView]


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except DecisionRuleError as error:
        raise ApplicationProblem(
            _RULE_STATUS[error.kind], error.code, error.message, error.details
        ) from error


def _work(work: ResearchWork | None) -> ResearchWorkView | None:
    if work is None:
        return None
    # Reached through its proposal, so it is a PROPOSAL-origin work and names its revision.
    assert work.proposal_version_id is not None
    return ResearchWorkView(
        id=work.id,
        title=work.title,
        research_type=work.research_type,
        status=work.status,
        proposal_version_id=work.proposal_version_id,
        created_at=work.created_at,
    )


def _view(decision: Decision) -> DecisionView:
    return DecisionView(
        id=decision.id,
        proposal_id=decision.proposal_id,
        version_id=decision.version_id,
        version_number=decision.version_number,
        decision=decision.outcome,
        rationale=decision.rationale,
        decided_by=PersonView(id=decision.actor_user_id, display_name=decision.actor_name),
        decided_by_role=decision.actor_role,
        previous_status=decision.previous_status,
        next_status=decision.next_status,
        policy_version=decision.policy_version,
        decided_at=decision.decided_at,
        research_work=_work(decision.research_work),
    )


@router.post(
    "/proposal-versions/{version_id}/reviews",
    response_model=DecisionView,
    status_code=status.HTTP_201_CREATED,
)
def decide_route(
    version_id: UUID,
    body: DecisionRequest,
    principal: ProposalReader,
    engine: EngineDependency,
    response: Response,
) -> DecisionView:
    """Approve, request revision of or reject this submitted revision, exactly once."""
    with _transaction(engine, write=True) as connection:
        decision, created = record_decision(
            connection,
            principal,
            version_id,
            outcome=body.decision,
            rationale=body.rationale,
            now=utc_now(),
        )
    if not created:
        response.status_code = status.HTTP_200_OK
    return _view(decision)


@router.get("/proposals/{proposal_id}/decisions", response_model=DecisionList)
def decisions_route(
    proposal_id: UUID, principal: ProposalReader, engine: EngineDependency
) -> DecisionList:
    """Every decision on a proposal, newest first."""
    with _transaction(engine, write=False) as connection:
        return DecisionList(
            items=[_view(item) for item in list_decisions(connection, principal, proposal_id)]
        )
