"""HTTP boundary for collaboration requests and verified recognition (RM-061)."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine

from app.collaboration_recognition.collaboration import (
    CollaborationRequest,
    EligibleWork,
    OutputReference,
    Person,
    RequestContent,
    Revision,
    Transition,
    create_request,
    decide,
    eligible_works,
    get_request,
    inbox,
    revise,
    withdraw,
)
from app.collaboration_recognition.recognition import (
    Recognition,
    RecognitionContent,
    grant_recognition,
    revoke_recognition,
    work_recognitions,
)
from app.collaboration_recognition.rules import EngagementRuleError
from app.identity.public import Principal, database_engine, require_principal, utc_now
from app.system.problems import ApplicationProblem

router = APIRouter()

EngineDependency = Annotated[Engine, Depends(database_engine)]
Viewer = Annotated[Principal, Depends(require_principal)]
IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=8, max_length=100, pattern=r"^[!-~]+$")
]
Limit = Annotated[int, Query(ge=1, le=50)]
_RULE_STATUS = {"not_found": 404, "forbidden": 403, "conflict": 409, "invalid": 422}

Kind = Literal["CONTINUATION", "CONTRIBUTION"]
Status = Literal["PENDING", "CLARIFICATION_REQUESTED", "ACCEPTED", "DECLINED", "WITHDRAWN"]
Action = Literal[
    "REQUESTED", "REVISED", "CLARIFICATION_REQUESTED", "ACCEPTED", "DECLINED", "WITHDRAWN"
]
Category = Literal["AWARD", "SHOWCASE_SELECTION", "EXTERNAL_ADOPTION", "OTHER"]


class RequestContentBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    summary: str = Field(min_length=10, max_length=200)
    plan: str = Field(min_length=10, max_length=1000)
    asks_for: str = Field(min_length=3, max_length=500)

    def content(self) -> RequestContent:
        return RequestContent(summary=self.summary, plan=self.plan, asks_for=self.asks_for)


class NewRequestBody(RequestContentBody):
    kind: Kind
    research_output_id: UUID | None = None


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["ACCEPT", "DECLINE", "REQUEST_CLARIFICATION"]
    revision_number: int = Field(ge=1)
    # The clarification question, or an optional reason for accepting or declining.
    note: str | None = Field(default=None, min_length=1, max_length=500)


class PersonView(BaseModel):
    id: UUID
    display_name: str


class OutputView(BaseModel):
    id: UUID
    output_type: str
    title: str


class RevisionView(BaseModel):
    number: int
    summary: str
    plan: str
    asks_for: str
    created_at: datetime


class TransitionView(BaseModel):
    sequence: int
    action: Action
    from_status: Status | None
    to_status: Status
    revision_number: int
    note: str | None
    actor: PersonView
    occurred_at: datetime


class RequestView(BaseModel):
    id: UUID
    kind: Kind
    status: Status
    direction: Literal["SENT", "RECEIVED"]
    # Only the requester and the recipient can ever read a request.
    visibility: Literal["PARTIES_ONLY"] = "PARTIES_ONLY"
    research_work_id: UUID
    work_title: str
    research_type: str
    output: OutputView | None
    requester: PersonView
    recipient: PersonView
    revision: RevisionView
    clarification_rounds: int
    max_clarification_rounds: int = 2
    created_at: datetime
    updated_at: datetime
    history: list[TransitionView]
    can_decide: bool
    can_request_clarification: bool
    can_withdraw: bool
    can_revise: bool


class InboxCountsView(BaseModel):
    all: int
    received: int
    sent: int
    needs_decision: int


class InboxView(BaseModel):
    box: Literal["all", "received", "sent"]
    counts: InboxCountsView
    items: list[RequestView]
    next_cursor: str | None


class EligibleWorkView(BaseModel):
    research_work_id: UUID
    title: str
    research_type: str
    status: str
    kind: Kind
    registered_year: int
    lead: PersonView
    outputs: list[OutputView]


class EligibleWorksView(BaseModel):
    items: list[EligibleWorkView]
    next_cursor: str | None


class RecognitionBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    category: Category
    title: str = Field(min_length=3, max_length=200)
    awarding_body: str = Field(min_length=2, max_length=200)
    achieved_on: date
    evidence_summary: str = Field(min_length=10, max_length=2000)
    evidence_reference: str | None = Field(default=None, min_length=1, max_length=500)
    research_output_id: UUID | None = None


class RevokeBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=10, max_length=1000)


class RecognitionView(BaseModel):
    id: UUID
    research_work_id: UUID
    category: Category
    title: str
    awarding_body: str
    achieved_on: date
    evidence_summary: str
    evidence_reference: str | None
    output: OutputView | None
    verifier: PersonView
    verifier_role: str
    recorded_at: datetime
    status: Literal["ACTIVE", "REVOKED"]
    revoked_at: datetime | None
    revoked_by: PersonView | None
    revoked_role: str | None
    revocation_reason: str | None


class WorkRecognitionsView(BaseModel):
    research_work_id: UUID
    # Recognition is visible to everyone who may see the work, and to no one else.
    visibility: Literal["WORK_AUDIENCE"] = "WORK_AUDIENCE"
    can_manage: bool
    items: list[RecognitionView]


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except EngagementRuleError as error:
        raise ApplicationProblem(
            _RULE_STATUS[error.kind], error.code, error.message, error.details
        ) from error


def _person(value: Person) -> PersonView:
    return PersonView(id=value.id, display_name=value.display_name)


def _output(value: OutputReference | None) -> OutputView | None:
    if value is None:
        return None
    return OutputView(id=value.id, output_type=value.output_type, title=value.title)


def _revision(value: Revision) -> RevisionView:
    return RevisionView(
        number=value.number,
        summary=value.summary,
        plan=value.plan,
        asks_for=value.asks_for,
        created_at=value.created_at,
    )


def _transition(value: Transition) -> TransitionView:
    return TransitionView(
        sequence=value.sequence,
        action=value.action,
        from_status=value.from_status,
        to_status=value.to_status,
        revision_number=value.revision_number,
        note=value.note,
        actor=_person(value.actor),
        occurred_at=value.occurred_at,
    )


def _request(value: CollaborationRequest) -> RequestView:
    return RequestView(
        id=value.id,
        kind=value.kind,
        status=value.status,
        direction=value.direction,
        research_work_id=value.research_work_id,
        work_title=value.work_title,
        research_type=value.research_type,
        output=_output(value.output),
        requester=_person(value.requester),
        recipient=_person(value.recipient),
        revision=_revision(value.revision),
        clarification_rounds=value.clarification_rounds,
        created_at=value.created_at,
        updated_at=value.updated_at,
        history=[_transition(item) for item in value.history],
        can_decide=value.can_decide,
        can_request_clarification=value.can_request_clarification,
        can_withdraw=value.can_withdraw,
        can_revise=value.can_revise,
    )


def _eligible(value: EligibleWork) -> EligibleWorkView:
    return EligibleWorkView(
        research_work_id=value.research_work_id,
        title=value.title,
        research_type=value.research_type,
        status=value.status,
        kind=value.kind,
        registered_year=value.registered_year,
        lead=_person(value.lead),
        outputs=[
            OutputView(id=item.id, output_type=item.output_type, title=item.title)
            for item in value.outputs
        ],
    )


def _recognition(value: Recognition) -> RecognitionView:
    return RecognitionView(
        id=value.id,
        research_work_id=value.research_work_id,
        category=value.category,
        title=value.title,
        awarding_body=value.awarding_body,
        achieved_on=value.achieved_on,
        evidence_summary=value.evidence_summary,
        evidence_reference=value.evidence_reference,
        output=_output(value.output),
        verifier=_person(value.verifier),
        verifier_role=value.verifier_role,
        recorded_at=value.recorded_at,
        status=value.status,
        revoked_at=value.revoked_at,
        revoked_by=None if value.revoked_by is None else _person(value.revoked_by),
        revoked_role=value.revoked_role,
        revocation_reason=value.revocation_reason,
    )


@router.get("/collaboration/eligible-works", response_model=EligibleWorksView)
def eligible_works_route(
    principal: Viewer,
    engine: EngineDependency,
    kind: Kind | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
    limit: Limit = 20,
) -> EligibleWorksView:
    """Works in the caller's department they may send a request about, as minimal cards."""
    with _transaction(engine, write=False) as connection:
        page = eligible_works(
            connection,
            principal,
            kind=kind,
            query=q.strip() if q else None,
            cursor=cursor,
            limit=limit,
            now=utc_now(),
        )
    return EligibleWorksView(
        items=[_eligible(item) for item in page.items], next_cursor=page.next_cursor
    )


def _inbox(
    principal: Principal,
    engine: Engine,
    *,
    box: Literal["all", "received", "sent"],
    research_work_id: UUID | None,
    cursor: str | None,
    limit: int,
) -> InboxView:
    with _transaction(engine, write=False) as connection:
        result = inbox(
            connection,
            principal,
            box=box,
            research_work_id=research_work_id,
            cursor=cursor,
            limit=limit,
            now=utc_now(),
        )
    return InboxView(
        box=box,
        counts=InboxCountsView(
            all=result.counts.all,
            received=result.counts.received,
            sent=result.counts.sent,
            needs_decision=result.counts.needs_decision,
        ),
        items=[_request(item) for item in result.items],
        next_cursor=result.next_cursor,
    )


@router.get("/collaboration-requests", response_model=InboxView)
def inbox_route(
    principal: Viewer,
    engine: EngineDependency,
    box: Literal["all", "received", "sent"] = "all",
    cursor: Annotated[str | None, Query(max_length=500)] = None,
    limit: Limit = 20,
) -> InboxView:
    """The requests the caller sent or received, newest first."""
    return _inbox(principal, engine, box=box, research_work_id=None, cursor=cursor, limit=limit)


@router.get("/research-works/{research_work_id}/collaboration-requests", response_model=InboxView)
def work_inbox_route(
    research_work_id: UUID,
    principal: Viewer,
    engine: EngineDependency,
    box: Literal["all", "received", "sent"] = "all",
    cursor: Annotated[str | None, Query(max_length=500)] = None,
    limit: Limit = 20,
) -> InboxView:
    """The caller's requests about one work."""
    return _inbox(
        principal,
        engine,
        box=box,
        research_work_id=research_work_id,
        cursor=cursor,
        limit=limit,
    )


@router.post(
    "/research-works/{research_work_id}/collaboration-requests",
    response_model=RequestView,
    status_code=status.HTTP_201_CREATED,
)
def create_request_route(
    research_work_id: UUID,
    body: NewRequestBody,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> RequestView:
    with _transaction(engine, write=True) as connection:
        request, created = create_request(
            connection,
            principal,
            research_work_id,
            kind=body.kind,
            output_id=body.research_output_id,
            content=body.content(),
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        view = _request(request)
    if not created:
        response.status_code = status.HTTP_200_OK
    return view


@router.get("/collaboration-requests/{request_id}", response_model=RequestView)
def request_route(request_id: UUID, principal: Viewer, engine: EngineDependency) -> RequestView:
    with _transaction(engine, write=False) as connection:
        return _request(get_request(connection, principal, request_id))


@router.post("/collaboration-requests/{request_id}/decision", response_model=RequestView)
def decision_route(
    request_id: UUID,
    body: DecisionBody,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
) -> RequestView:
    with _transaction(engine, write=True) as connection:
        return _request(
            decide(
                connection,
                principal,
                request_id,
                decision=body.decision,
                revision_number=body.revision_number,
                note=body.note,
                idempotency_key=idempotency_key,
                now=utc_now(),
            )
        )


@router.post("/collaboration-requests/{request_id}/withdraw", response_model=RequestView)
def withdraw_route(
    request_id: UUID,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
) -> RequestView:
    with _transaction(engine, write=True) as connection:
        return _request(
            withdraw(
                connection, principal, request_id, idempotency_key=idempotency_key, now=utc_now()
            )
        )


@router.post("/collaboration-requests/{request_id}/revisions", response_model=RequestView)
def revise_route(
    request_id: UUID,
    body: RequestContentBody,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
) -> RequestView:
    with _transaction(engine, write=True) as connection:
        return _request(
            revise(
                connection,
                principal,
                request_id,
                content=body.content(),
                idempotency_key=idempotency_key,
                now=utc_now(),
            )
        )


@router.get("/research-works/{research_work_id}/recognitions", response_model=WorkRecognitionsView)
def recognitions_route(
    research_work_id: UUID, principal: Viewer, engine: EngineDependency
) -> WorkRecognitionsView:
    with _transaction(engine, write=False) as connection:
        found = work_recognitions(connection, principal, research_work_id, now=utc_now())
    return WorkRecognitionsView(
        research_work_id=found.research_work_id,
        can_manage=found.can_manage,
        items=[_recognition(item) for item in found.items],
    )


@router.post(
    "/research-works/{research_work_id}/recognitions",
    response_model=RecognitionView,
    status_code=status.HTTP_201_CREATED,
)
def grant_route(
    research_work_id: UUID,
    body: RecognitionBody,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> RecognitionView:
    content = RecognitionContent(
        category=body.category,
        title=body.title,
        awarding_body=body.awarding_body,
        achieved_on=body.achieved_on,
        evidence_summary=body.evidence_summary,
        evidence_reference=body.evidence_reference,
        research_output_id=body.research_output_id,
    )
    with _transaction(engine, write=True) as connection:
        recognition, created = grant_recognition(
            connection,
            principal,
            research_work_id,
            content,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        view = _recognition(recognition)
    if not created:
        response.status_code = status.HTTP_200_OK
    return view


@router.post("/recognitions/{recognition_id}/revoke", response_model=RecognitionView)
def revoke_route(
    recognition_id: UUID,
    body: RevokeBody,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
) -> RecognitionView:
    with _transaction(engine, write=True) as connection:
        recognition, _created = revoke_recognition(
            connection,
            principal,
            recognition_id,
            reason=body.reason,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        return _recognition(recognition)
