"""HTTP surface for validated historical import (RM-082)."""

from collections import Counter
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine

from app.documents_submissions.public import (
    FileRejected,
    SubmissionFileStore,
    SubmissionSettings,
    TooLarge,
    UploadMalformed,
    new_storage_id,
    receive_upload,
    validate_upload,
)
from app.identity.public import (
    Principal,
    database_engine,
    require_principal,
    search_active_users,
    utc_now,
)
from app.imports import service
from app.imports.service import BatchDetail, ImportRuleError, RecordView
from app.research_knowledge.public import active_research_areas
from app.system.problems import ApplicationProblem

router = APIRouter()
EngineDependency = Annotated[Engine, Depends(database_engine)]
Viewer = Annotated[Principal, Depends(require_principal)]
IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=8, max_length=100, pattern=r"^[!-~]+$")
]
_RULE_STATUS = {"not_found": 404, "forbidden": 403, "conflict": 409, "invalid": 422}
MAX_MANIFEST_BYTES = 2 * 1024 * 1024


def staging_store(request: Request) -> SubmissionFileStore:
    return request.app.state.import_staging_store


def submission_store(request: Request) -> SubmissionFileStore:
    return request.app.state.submission_store


def submission_settings(request: Request) -> SubmissionSettings:
    return request.app.state.submission_settings


Staging = Annotated[SubmissionFileStore, Depends(staging_store)]
Submissions = Annotated[SubmissionFileStore, Depends(submission_store)]
Settings = Annotated[SubmissionSettings, Depends(submission_settings)]


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except ImportRuleError as error:
        raise ApplicationProblem(
            _RULE_STATUS[error.kind], error.code, error.message, error.details
        ) from error


# Requests


class BatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: UUID
    label: str = Field(max_length=1000)
    manifest: dict[str, Any]


class ReconciliationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["PERSON", "RESEARCH_AREA", "DUPLICATE", "RECORD"]
    subject: str = Field(min_length=1, max_length=320)
    decision: Literal["MAPPED", "NOT_DUPLICATE", "EXCLUDED", "INCLUDED"]
    target_id: UUID | None = None
    rationale: str | None = Field(default=None, max_length=10_000)


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["APPROVED", "REJECTED"]
    rationale: str = Field(max_length=10_000)


class SupersessionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rationale: str = Field(max_length=10_000)


# Views


class PersonRef(BaseModel):
    id: UUID
    display_name: str


class DepartmentView(BaseModel):
    id: UUID
    code: str
    name: str


class IssueView(BaseModel):
    code: str
    field: str
    subject: str | None
    message: str


class NamedPerson(BaseModel):
    role: Literal["lead", "co_researcher", "supervisor"]
    name: str
    email: str
    account: PersonRef | None


class AreaLabel(BaseModel):
    label: str
    area: PersonRef | None


class FileView(BaseModel):
    filename: str
    declared_sha256: str
    state: Literal["MISSING", "PENDING_SCAN", "CLEAN", "INFECTED"]
    sha256: str | None
    size_bytes: int | None
    media_type: str | None
    scanned_at: datetime | None


class ReconciliationView(BaseModel):
    id: UUID
    kind: str
    subject: str
    decision: str
    target: PersonRef | None
    rationale: str | None
    decided_by: PersonRef
    decided_at: datetime


class ResultView(BaseModel):
    research_work_id: UUID
    submission_version_id: UUID
    processing: str
    search: str
    graph: str


class RecordItem(BaseModel):
    id: UUID
    ordinal: int
    source_id: str
    title: str
    research_type: str
    academic_year: str
    work_status: str
    abstract: str | None
    keywords: list[str]
    status: Literal["PENDING", "VALID", "BLOCKED", "EXCLUDED", "COMMITTED"]
    issues: list[IssueView]
    people: list[NamedPerson]
    research_areas: list[AreaLabel]
    file: FileView
    reconciliations: list[ReconciliationView]
    result: ResultView | None


class ApprovalView(BaseModel):
    outcome: Literal["APPROVED", "REJECTED"]
    rationale: str
    validation_digest: str
    decided_by: PersonRef
    decided_as_role: str
    decided_at: datetime


class DryRunView(BaseModel):
    """What commit would create from the current report."""

    research_works: int
    documents: int
    co_researchers: int
    supervisors: int
    research_area_links: int
    excluded: int
    blocked: int
    pending: int


class Permissions(BaseModel):
    stage: bool
    validation: bool
    decide: bool
    commit: bool
    supersede: bool


class BatchSummary(BaseModel):
    id: UUID
    label: str
    department: DepartmentView
    state: str
    record_count: int
    created_by: PersonRef
    created_at: datetime
    updated_at: datetime


class BatchView(BatchSummary):
    schema_version: str
    manifest_sha256: str
    validation_digest: str | None
    validated_at: datetime | None
    approval: ApprovalView | None
    committed_by: PersonRef | None
    committed_at: datetime | None
    superseded_by: PersonRef | None
    superseded_at: datetime | None
    supersession_rationale: str | None
    dry_run: DryRunView
    can: Permissions
    records: list[RecordItem]


class BatchList(BaseModel):
    items: list[BatchSummary]


class CandidateView(BaseModel):
    id: UUID
    display_name: str
    email: str


class CandidateList(BaseModel):
    items: list[CandidateView]


class AreaList(BaseModel):
    items: list[PersonRef]


def _person(names: dict[UUID, str], user_id: UUID | None) -> PersonRef | None:
    return None if user_id is None else PersonRef(id=user_id, display_name=names.get(user_id, ""))


def _record(detail: BatchDetail, item: RecordView) -> RecordItem:
    payload = item.payload
    resolution = item.resolution
    names = detail.people
    people = [
        NamedPerson(
            role="lead",
            name=payload.lead.name,
            email=payload.lead.email,
            account=_person(names, None if resolution is None else resolution.lead),
        )
    ]
    people += [
        NamedPerson(
            role="co_researcher",
            name=person.name,
            email=person.email,
            account=_person(
                names,
                None
                if resolution is None or index >= len(resolution.co_researchers)
                else resolution.co_researchers[index],
            ),
        )
        for index, person in enumerate(payload.co_researchers)
    ]
    if payload.supervisor is not None:
        people.append(
            NamedPerson(
                role="supervisor",
                name=payload.supervisor.name,
                email=payload.supervisor.email,
                account=_person(names, None if resolution is None else resolution.supervisor),
            )
        )
    areas = [
        AreaLabel(
            label=label,
            area=(
                None
                if resolution is None
                or index >= len(resolution.research_areas)
                or resolution.research_areas[index] is None
                else PersonRef(
                    id=resolution.research_areas[index],  # type: ignore[arg-type]
                    display_name=detail.areas.get(resolution.research_areas[index], ""),  # type: ignore[arg-type]
                )
            ),
        )
        for index, label in enumerate(payload.research_areas)
    ]
    result = (
        None
        if item.research_work_id is None or item.submission_version_id is None
        else ResultView(
            research_work_id=item.research_work_id,
            submission_version_id=item.submission_version_id,
            processing=item.processing or "QUEUED",
            search=item.search or "WAITING",
            graph=item.graph or "WAITING",
        )
    )
    return RecordItem(
        id=item.id,
        ordinal=item.ordinal,
        source_id=item.source_id,
        title=payload.title,
        research_type=payload.research_type,
        academic_year=payload.academic_year,
        work_status=payload.status,
        abstract=payload.abstract,
        keywords=list(payload.keywords),
        status=item.status,  # type: ignore[arg-type]
        issues=[IssueView.model_validate(issue) for issue in item.issues],
        people=people,
        research_areas=areas,
        file=FileView(
            filename=payload.document.filename,
            declared_sha256=payload.document.sha256,
            state=item.scan_status,  # type: ignore[arg-type]
            sha256=item.file_sha256,
            size_bytes=item.file_size,
            media_type=item.media_type,
            scanned_at=item.scanned_at,
        ),
        reconciliations=[
            ReconciliationView(
                id=decision.id,
                kind=decision.kind,
                subject=decision.subject,
                decision=decision.decision,
                target=(
                    None
                    if decision.target_id is None
                    else PersonRef(
                        id=decision.target_id,
                        display_name=names.get(decision.target_id)
                        or detail.areas.get(decision.target_id, ""),
                    )
                ),
                rationale=decision.rationale,
                decided_by=PersonRef(
                    id=decision.decided_by, display_name=names.get(decision.decided_by, "")
                ),
                decided_at=decision.decided_at,
            )
            for decision in item.reconciliations
        ],
        result=result,
    )


def _summary(batch: service.Batch, names: dict[UUID, str]) -> BatchSummary:
    return BatchSummary(
        id=batch.id,
        label=batch.label,
        department=DepartmentView(
            id=batch.department.id, code=batch.department.code, name=batch.department.name
        ),
        state=batch.state,
        record_count=batch.record_count,
        created_by=PersonRef(id=batch.created_by, display_name=names.get(batch.created_by, "")),
        created_at=batch.created_at,
        updated_at=batch.updated_at,
    )


def _view(principal: Principal, detail: BatchDetail) -> BatchView:
    batch = detail.batch
    names = detail.people
    records = [_record(detail, item) for item in detail.records]
    statuses = Counter(record.status for record in records)
    valid = [record for record in records if record.status in {"VALID", "COMMITTED"}]
    administrator = service.is_administrator(principal)
    approver = service.approver_role(principal, batch.department) is not None
    open_batch = batch.state not in service.CLOSED_STATES
    approval = detail.approval
    return BatchView(
        **_summary(batch, names).model_dump(),
        schema_version=batch.schema_version,
        manifest_sha256=batch.manifest_sha256,
        validation_digest=batch.validation_digest,
        validated_at=batch.validated_at,
        approval=(
            None
            if approval is None
            else ApprovalView(
                outcome=approval.outcome,  # type: ignore[arg-type]
                rationale=approval.rationale,
                validation_digest=approval.validation_digest,
                decided_by=PersonRef(
                    id=approval.decided_by, display_name=names.get(approval.decided_by, "")
                ),
                decided_as_role=approval.decided_as_role,
                decided_at=approval.decided_at,
            )
        ),
        committed_by=_person(names, batch.committed_by),
        committed_at=batch.committed_at,
        superseded_by=_person(names, batch.superseded_by),
        superseded_at=batch.superseded_at,
        supersession_rationale=batch.supersession_rationale,
        dry_run=DryRunView(
            research_works=len(valid),
            documents=len(valid),
            co_researchers=sum(
                sum(person.role == "co_researcher" for person in record.people) for record in valid
            ),
            supervisors=sum(
                any(person.role == "supervisor" for person in record.people) for record in valid
            ),
            research_area_links=sum(len(record.research_areas) for record in valid),
            excluded=statuses["EXCLUDED"],
            blocked=statuses["BLOCKED"],
            pending=statuses["PENDING"],
        ),
        can=Permissions(
            stage=administrator and open_batch,
            validation=administrator and open_batch,
            decide=approver
            and batch.created_by != principal.user_id
            and batch.state == "VALIDATED",
            commit=administrator and batch.state == "APPROVED",
            supersede=administrator and batch.state == "COMMITTED",
        ),
        records=records,
    )


def _detail_view(connection: Connection, principal: Principal, batch_id: UUID) -> BatchView:
    return _view(principal, service.batch_detail(connection, principal, batch_id))


# Routes


@router.get("/import-batches", response_model=BatchList)
def list_route(principal: Viewer, engine: EngineDependency) -> BatchList:
    with _transaction(engine, write=False) as connection:
        batches = service.list_batches(connection, principal)
        from app.identity.public import display_names

        names = display_names(connection, {batch.created_by for batch in batches})
        return BatchList(items=[_summary(batch, names) for batch in batches])


@router.post("/import-batches", response_model=BatchView, status_code=status.HTTP_201_CREATED)
def create_route(
    body: BatchBody,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> BatchView:
    with _transaction(engine, write=True) as connection:
        batch_id, created = service.create_batch(
            connection,
            principal,
            department_id=body.department_id,
            label=body.label,
            manifest=body.manifest,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        view = _detail_view(connection, principal, batch_id)
    if not created:
        response.status_code = status.HTTP_200_OK
    return view


@router.get("/import-batches/{batch_id}", response_model=BatchView)
def detail_route(batch_id: UUID, principal: Viewer, engine: EngineDependency) -> BatchView:
    with _transaction(engine, write=False) as connection:
        return _detail_view(connection, principal, batch_id)


@router.post("/import-records/{record_id}/file", response_model=BatchView)
async def file_route(
    record_id: UUID,
    request: Request,
    principal: Viewer,
    engine: EngineDependency,
    staging: Staging,
    settings: Settings,
) -> BatchView:
    """Stage one record's file. It must match the manifest's declared SHA-256."""

    def check() -> str:
        with _transaction(engine, write=False) as connection:
            return service.check_file_target(connection, principal, record_id)

    await run_in_threadpool(check)
    try:
        received = await receive_upload(request, staging, settings.max_bytes)
    except TooLarge as error:
        raise ApplicationProblem(
            413, "file_too_large", "This file is larger than the upload limit."
        ) from error
    except UploadMalformed as error:
        raise ApplicationProblem(
            422,
            "upload_invalid",
            error.message,
            {"field_errors": [{"field": "file", "message": error.message}]},
        ) from error
    storage_id = new_storage_id()

    def record() -> tuple[BatchView, str | None]:
        accepted = validate_upload(
            received.incoming.path,
            size=received.incoming.size,
            filename=received.filename,
            declared_type=received.declared_type,
            allowed=settings.allowed_kinds,
        )
        with _transaction(engine, write=True) as connection:
            replaced = service.stage_file(
                connection,
                principal,
                record_id,
                storage_id=storage_id,
                sha256=received.incoming.sha256,
                size=received.incoming.size,
                filename=accepted.filename,
                media_type=accepted.media_type,
                now=utc_now(),
            )
            staging.quarantine(received.incoming, storage_id)
            row_batch = service.batch_of_record(connection, record_id)
            return _detail_view(connection, principal, row_batch), replaced

    try:
        view, replaced = await run_in_threadpool(record)
    except FileRejected as error:
        received.incoming.discard()
        raise ApplicationProblem(
            error.status,
            error.code,
            error.message,
            {"field_errors": [{"field": "file", "message": error.message}]},
        ) from error
    except BaseException:
        received.incoming.discard()
        staging.remove(storage_id, "quarantine")
        raise
    if replaced is not None:
        # The earlier staged file is no longer the record's; nothing references it.
        staging.remove(replaced, "quarantine")
        staging.remove(replaced, "clean")
    return view


@router.post(
    "/import-records/{record_id}/reconciliations",
    response_model=BatchView,
    status_code=status.HTTP_201_CREATED,
)
def reconciliation_route(
    record_id: UUID, body: ReconciliationBody, principal: Viewer, engine: EngineDependency
) -> BatchView:
    with _transaction(engine, write=True) as connection:
        service.reconcile(
            connection,
            principal,
            record_id,
            kind=body.kind,
            subject=body.subject,
            decision=body.decision,
            target_id=body.target_id,
            rationale=body.rationale,
            now=utc_now(),
        )
        return _detail_view(connection, principal, service.batch_of_record(connection, record_id))


@router.post("/import-batches/{batch_id}/validation", response_model=BatchView)
def validation_route(batch_id: UUID, principal: Viewer, engine: EngineDependency) -> BatchView:
    with _transaction(engine, write=True) as connection:
        service.validate(connection, principal, batch_id, now=utc_now())
        return _detail_view(connection, principal, batch_id)


@router.post(
    "/import-batches/{batch_id}/decisions",
    response_model=BatchView,
    status_code=status.HTTP_201_CREATED,
)
def decision_route(
    batch_id: UUID,
    body: DecisionBody,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> BatchView:
    with _transaction(engine, write=True) as connection:
        created = service.decide(
            connection,
            principal,
            batch_id,
            outcome=body.outcome,
            rationale=body.rationale,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        view = _detail_view(connection, principal, batch_id)
    if not created:
        response.status_code = status.HTTP_200_OK
    return view


@router.post(
    "/import-batches/{batch_id}/commit",
    response_model=BatchView,
    status_code=status.HTTP_201_CREATED,
)
def commit_route(
    batch_id: UUID,
    principal: Viewer,
    engine: EngineDependency,
    staging: Staging,
    submissions: Submissions,
    response: Response,
) -> BatchView:
    """Commit atomically. Repeating it after success returns the committed batch."""
    with _transaction(engine, write=True) as connection:
        created = service.commit(
            connection,
            principal,
            batch_id,
            staging=staging,
            submissions=submissions,
            now=utc_now(),
        )
    with _transaction(engine, write=False) as connection:
        view = _detail_view(connection, principal, batch_id)
    if not created:
        response.status_code = status.HTTP_200_OK
    return view


@router.post("/import-batches/{batch_id}/supersession", response_model=BatchView)
def supersession_route(
    batch_id: UUID, body: SupersessionBody, principal: Viewer, engine: EngineDependency
) -> BatchView:
    with _transaction(engine, write=True) as connection:
        service.supersede(connection, principal, batch_id, rationale=body.rationale, now=utc_now())
        return _detail_view(connection, principal, batch_id)


@router.get("/import-batches/{batch_id}/people", response_model=CandidateList)
def people_route(
    batch_id: UUID,
    principal: Viewer,
    engine: EngineDependency,
    q: Annotated[str, Query(min_length=3, max_length=100)],
) -> CandidateList:
    """Existing active accounts a research administrator may map a person to."""
    with _transaction(engine, write=False) as connection:
        service.require_reconciler(connection, principal, batch_id)
        return CandidateList(
            items=[
                CandidateView(id=user.id, display_name=user.display_name, email=user.email)
                for user in search_active_users(connection, q)
            ]
        )


@router.get("/import-batches/{batch_id}/research-areas", response_model=AreaList)
def areas_route(batch_id: UUID, principal: Viewer, engine: EngineDependency) -> AreaList:
    with _transaction(engine, write=False) as connection:
        service.require_reconciler(connection, principal, batch_id)
        return AreaList(
            items=[
                PersonRef(id=area.id, display_name=area.name)
                for area in active_research_areas(connection)
            ]
        )
