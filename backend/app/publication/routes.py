from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine

from app.identity.public import (
    Principal,
    database_engine,
    display_names,
    require_principal,
    utc_now,
)
from app.publication.service import (
    DecisionOutcome,
    EmbargoScope,
    MetadataField,
    PublicationDecision,
    PublicationRecord,
    PublicationRequest,
    PublicationRuleError,
    create_request,
    decide_request,
    requests_for_output,
    review_queue,
    visible_request,
)
from app.system.problems import ApplicationProblem

router = APIRouter()
EngineDependency = Annotated[Engine, Depends(database_engine)]
Viewer = Annotated[Principal, Depends(require_principal)]
IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=8, max_length=100, pattern=r"^[!-~]+$")
]
_RULE_STATUS = {"not_found": 404, "forbidden": 403, "conflict": 409, "invalid": 422}


class EmbargoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: EmbargoScope
    until: datetime | None = None


class PublicationRequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metadata_fields: list[MetadataField] = Field(min_length=1, max_length=6)
    public_summary: str | None = Field(default=None, max_length=10_000)
    rights_basis: str = Field(max_length=10_000)
    full_text_permission: bool
    source_submission_version_id: UUID | None = None
    embargo: EmbargoRequest


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: DecisionOutcome
    rationale: str = Field(max_length=10_000)


class PersonView(BaseModel):
    id: UUID
    display_name: str


class EligibilityView(BaseModel):
    eligible: bool
    work_status: str
    reason: str


class SourceVersionView(BaseModel):
    id: UUID
    version_number: int
    original_filename: str
    media_type: str
    sha256: str
    scan_status: Literal["CLEAN"]


class FileIntentView(BaseModel):
    full_text_permission: bool
    source_submission_version: SourceVersionView | None


class EmbargoView(BaseModel):
    scope: EmbargoScope
    until: datetime | None


class OutputSnapshotView(BaseModel):
    id: UUID
    title: str
    output_type: str


class WorkSnapshotView(BaseModel):
    id: UUID
    research_type: str
    faculty: str
    department: str


class DecisionView(BaseModel):
    id: UUID
    outcome: DecisionOutcome
    rationale: str
    decided_by: PersonView
    decided_as_role: str
    decided_at: datetime


class PublicationRecordView(BaseModel):
    id: UUID
    public_identifier: str
    title: str | None
    public_summary: str | None
    research_type: str | None
    output_type: str | None
    faculty: str | None
    department: str | None
    full_text_permitted: bool
    embargo: EmbargoView
    created_at: datetime


class PublicationRequestView(BaseModel):
    id: UUID
    state: Literal["PENDING", "APPROVED", "REJECTED"]
    output: OutputSnapshotView
    research_work: WorkSnapshotView
    requested_by: PersonView
    requested_at: datetime
    metadata_fields: list[MetadataField]
    public_summary: str | None
    rights_basis: str
    eligibility: EligibilityView
    file_intent: FileIntentView
    embargo: EmbargoView
    decision: DecisionView | None
    publication_record: PublicationRecordView | None


class PublicationRequestList(BaseModel):
    items: list[PublicationRequestView]


class DecisionResult(BaseModel):
    request: PublicationRequestView
    decision: DecisionView
    publication_record: PublicationRecordView | None


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except PublicationRuleError as error:
        raise ApplicationProblem(
            _RULE_STATUS[error.kind], error.code, error.message, error.details
        ) from error


def _decision_view(
    connection: Connection, decision: PublicationDecision | None
) -> DecisionView | None:
    if decision is None:
        return None
    name = display_names(connection, [decision.decided_by]).get(decision.decided_by, "")
    return DecisionView(
        id=decision.id,
        outcome=cast(DecisionOutcome, decision.outcome),
        rationale=decision.rationale,
        decided_by=PersonView(id=decision.decided_by, display_name=name),
        decided_as_role=decision.decided_as_role,
        decided_at=decision.decided_at,
    )


def _record_view(record: PublicationRecord | None) -> PublicationRecordView | None:
    if record is None:
        return None
    return PublicationRecordView(
        id=record.id,
        public_identifier=record.public_identifier,
        title=record.title,
        public_summary=record.public_summary,
        research_type=record.research_type,
        output_type=record.output_type,
        faculty=record.faculty_name,
        department=record.department_name,
        full_text_permitted=record.full_text_permitted,
        embargo=EmbargoView(
            scope=cast(EmbargoScope, record.embargo_scope),
            until=record.embargo_until,
        ),
        created_at=record.created_at,
    )


def _request_view(connection: Connection, item: PublicationRequest) -> PublicationRequestView:
    requester_name = display_names(connection, [item.requested_by]).get(item.requested_by, "")
    source = (
        None
        if item.source_submission_version_id is None
        else SourceVersionView(
            id=item.source_submission_version_id,
            version_number=item.source_version_number or 0,
            original_filename=item.source_original_filename or "",
            media_type=item.source_media_type or "",
            sha256=item.source_sha256 or "",
            scan_status="CLEAN",
        )
    )
    return PublicationRequestView(
        id=item.id,
        state=cast(Literal["PENDING", "APPROVED", "REJECTED"], item.state),
        output=OutputSnapshotView(
            id=item.research_output_id,
            title=item.output_title,
            output_type=item.output_type,
        ),
        research_work=WorkSnapshotView(
            id=item.research_work_id,
            research_type=item.research_type,
            faculty=item.faculty_name,
            department=item.department_name,
        ),
        requested_by=PersonView(id=item.requested_by, display_name=requester_name),
        requested_at=item.requested_at,
        metadata_fields=cast(list[MetadataField], list(item.metadata_fields)),
        public_summary=item.public_summary,
        rights_basis=item.rights_basis,
        eligibility=EligibilityView(
            eligible=True,
            work_status=item.work_status,
            reason=item.eligibility_reason,
        ),
        file_intent=FileIntentView(
            full_text_permission=item.full_text_permission,
            source_submission_version=source,
        ),
        embargo=EmbargoView(
            scope=cast(EmbargoScope, item.embargo_scope),
            until=item.embargo_until,
        ),
        decision=_decision_view(connection, item.decision),
        publication_record=_record_view(item.publication_record),
    )


@router.post(
    "/research-outputs/{output_id}/publication-requests",
    response_model=PublicationRequestView,
    status_code=status.HTTP_201_CREATED,
)
def create_request_route(
    output_id: UUID,
    body: PublicationRequestBody,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> PublicationRequestView:
    with _transaction(engine, write=True) as connection:
        item, created = create_request(
            connection,
            principal,
            output_id,
            metadata_fields=body.metadata_fields,
            public_summary=body.public_summary,
            rights_basis=body.rights_basis,
            full_text_permission=body.full_text_permission,
            source_submission_version_id=body.source_submission_version_id,
            embargo_scope=body.embargo.scope,
            embargo_until=body.embargo.until,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        view = _request_view(connection, item)
    if not created:
        response.status_code = status.HTTP_200_OK
    return view


@router.get(
    "/research-outputs/{output_id}/publication-requests",
    response_model=PublicationRequestList,
)
def output_requests_route(
    output_id: UUID, principal: Viewer, engine: EngineDependency
) -> PublicationRequestList:
    with _transaction(engine, write=False) as connection:
        return PublicationRequestList(
            items=[
                _request_view(connection, item)
                for item in requests_for_output(connection, principal, output_id, now=utc_now())
            ]
        )


@router.get("/publication-requests", response_model=PublicationRequestList)
def queue_route(
    principal: Viewer,
    engine: EngineDependency,
    state: Annotated[Literal["PENDING", "DECIDED", "ALL"], Query()] = "PENDING",
) -> PublicationRequestList:
    with _transaction(engine, write=False) as connection:
        return PublicationRequestList(
            items=[
                _request_view(connection, item)
                for item in review_queue(connection, principal, state=state)
            ]
        )


@router.get("/publication-requests/{request_id}", response_model=PublicationRequestView)
def request_route(
    request_id: UUID, principal: Viewer, engine: EngineDependency
) -> PublicationRequestView:
    with _transaction(engine, write=False) as connection:
        return _request_view(connection, visible_request(connection, principal, request_id))


@router.post(
    "/publication-requests/{request_id}/decisions",
    response_model=DecisionResult,
    status_code=status.HTTP_201_CREATED,
)
def decision_route(
    request_id: UUID,
    body: DecisionBody,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> DecisionResult:
    with _transaction(engine, write=True) as connection:
        item, created = decide_request(
            connection,
            principal,
            request_id,
            outcome=body.outcome,
            rationale=body.rationale,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        view = _request_view(connection, item)
    if not created:
        response.status_code = status.HTTP_200_OK
    assert view.decision is not None
    return DecisionResult(
        request=view,
        decision=view.decision,
        publication_record=view.publication_record,
    )
