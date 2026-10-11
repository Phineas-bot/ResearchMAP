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
    publication_options,
    requests_for_output,
    review_queue,
    visible_request,
    withdraw_record,
)
from app.research_lifecycle.public import parse_semester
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
    # RM-071: approved public authors and research areas, in display order.
    author_user_ids: list[UUID] = Field(default_factory=list[UUID], max_length=50)
    research_area_ids: list[UUID] = Field(default_factory=list[UUID], max_length=20)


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


class WithdrawalView(BaseModel):
    id: UUID
    rationale: str
    withdrawn_by: PersonView
    withdrawn_as_role: str
    withdrawn_at: datetime


class PublicationRecordView(BaseModel):
    id: UUID
    public_identifier: str
    title: str | None
    public_summary: str | None
    research_type: str | None
    output_type: str | None
    faculty: str | None
    department: str | None
    authors: list[str]
    research_areas: list[str]
    full_text_permitted: bool
    embargo: EmbargoView
    embargo_released_at: datetime | None
    withdrawal: WithdrawalView | None
    created_at: datetime


class SelectedAuthorView(BaseModel):
    id: UUID
    display_name: str


class SelectedAreaView(BaseModel):
    id: UUID
    name: str


class AuthorOptionView(SelectedAuthorView):
    contribution_role: Literal["lead", "co_researcher"]


class PublicationOptionsView(BaseModel):
    authors: list[AuthorOptionView]
    research_areas: list[SelectedAreaView]


class WithdrawalBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rationale: str = Field(max_length=10_000)


class WithdrawalResult(BaseModel):
    publication_record: PublicationRecordView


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
    authors: list[SelectedAuthorView]
    research_areas: list[SelectedAreaView]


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


def _record_view(
    connection: Connection, record: PublicationRecord | None
) -> PublicationRecordView | None:
    if record is None:
        return None
    withdrawal = record.withdrawal
    withdrawn_by = (
        None
        if withdrawal is None
        else display_names(connection, [withdrawal.withdrawn_by]).get(withdrawal.withdrawn_by, "")
    )
    return PublicationRecordView(
        authors=list(record.authors),
        research_areas=list(record.research_areas),
        embargo_released_at=record.embargo_released_at,
        withdrawal=(
            None
            if withdrawal is None
            else WithdrawalView(
                id=withdrawal.id,
                rationale=withdrawal.rationale,
                withdrawn_by=PersonView(
                    id=withdrawal.withdrawn_by, display_name=withdrawn_by or ""
                ),
                withdrawn_as_role=withdrawal.withdrawn_as_role,
                withdrawn_at=withdrawal.withdrawn_at,
            )
        ),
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
        publication_record=_record_view(connection, item.publication_record),
        authors=[
            SelectedAuthorView(id=author.user_id, display_name=author.display_name)
            for author in item.authors
        ],
        research_areas=[
            SelectedAreaView(id=area.id, name=area.name) for area in item.research_areas
        ],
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
            author_user_ids=body.author_user_ids,
            research_area_ids=body.research_area_ids,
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


@router.get(
    "/research-outputs/{output_id}/publication-options",
    response_model=PublicationOptionsView,
)
def publication_options_route(
    output_id: UUID, principal: Viewer, engine: EngineDependency
) -> PublicationOptionsView:
    """The authors and verified research areas a requester may select (RM-071)."""
    with _transaction(engine, write=False) as connection:
        options = publication_options(connection, principal, output_id, now=utc_now())
    return PublicationOptionsView(
        authors=[
            AuthorOptionView(
                id=author.user_id,
                display_name=author.display_name,
                contribution_role=cast(Literal["lead", "co_researcher"], author.contribution_role),
            )
            for author in options.authors
        ],
        research_areas=[
            SelectedAreaView(id=area.id, name=area.name) for area in options.research_areas
        ],
    )


@router.post(
    "/publication-records/{record_id}/withdrawals",
    response_model=WithdrawalResult,
    status_code=status.HTTP_201_CREATED,
)
def withdrawal_route(
    record_id: UUID,
    body: WithdrawalBody,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> WithdrawalResult:
    """Withdraw a public record at once; the record and its history are kept (RM-071)."""
    with _transaction(engine, write=True) as connection:
        record, created = withdraw_record(
            connection,
            principal,
            record_id,
            rationale=body.rationale,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        view = _record_view(connection, record)
    if not created:
        response.status_code = status.HTTP_200_OK
    assert view is not None
    return WithdrawalResult(publication_record=view)


@router.get("/publication-requests", response_model=PublicationRequestList)
def queue_route(
    principal: Viewer,
    engine: EngineDependency,
    state: Annotated[Literal["PENDING", "DECIDED", "ALL"], Query()] = "PENDING",
    research_type: Literal["BSC_PROJECT", "MASTERS_THESIS", "FACULTY_RESEARCH"] | None = None,
    semester: Annotated[str | None, Query(max_length=36)] = None,
) -> PublicationRequestList:
    with _transaction(engine, write=False) as connection:
        queue = review_queue(
            connection,
            principal,
            state=state,
            research_type=research_type,
            semester=parse_semester(semester),
        )
        return PublicationRequestList(items=[_request_view(connection, item) for item in queue])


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
