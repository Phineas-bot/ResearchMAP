"""Visibility-preserving APIs for exact-version compliance reports."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal, cast
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Response, status
from pydantic import BaseModel
from sqlalchemy import Connection, Engine

from app.documents_submissions.public import (
    compliance_source,
    submission_version_access,
)
from app.identity.public import Principal, database_engine, require_principal, utc_now
from app.quality_integrity.compliance import (
    SAFE_FAILURES,
    ComplianceRuleError,
    ComplianceRun,
    Finding,
    findings_for_run,
    get_run,
    queue_retry,
    queue_run,
    runs_for_version,
    was_retried,
)
from app.system.observability import current_correlation_id
from app.system.problems import ApplicationProblem

router = APIRouter()
EngineDependency = Annotated[Engine, Depends(database_engine)]
Viewer = Annotated[Principal, Depends(require_principal)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=100)]


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except ComplianceRuleError as error:
        raise ApplicationProblem(error.status, error.code, error.message) from error


class FailureView(BaseModel):
    code: str
    message: str
    retryable: bool


class FindingView(BaseModel):
    ordinal: int
    rule_id: str
    rule_type: str
    title: str
    severity: Literal["INFO", "WARNING", "ERROR"]
    outcome: Literal["PASS", "FAIL", "NOT_EVALUATED"]
    expected_value: dict[str, object]
    actual_value: dict[str, object]
    evidence: dict[str, object]
    advisory_evidence: bool


class ComplianceRunView(BaseModel):
    id: UUID
    submission_version_id: UUID
    processing_run_id: UUID
    standard_version_id: UUID | None
    activation_id: UUID | None
    retry_of_run_id: UUID | None
    run_kind: Literal["SUBMITTED", "PRE_SUBMISSION"]
    status: Literal["QUEUED", "PROCESSING", "COMPLETE", "FAILED", "NO_APPLICABLE_STANDARD"]
    binding_time: datetime
    engine_version: str
    input_digest: str
    failure: FailureView | None
    queued_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    findings: list[FindingView]
    can_retry: bool


class ComplianceListView(BaseModel):
    submission_version_id: UUID
    items: list[ComplianceRunView]


def _finding(item: Finding) -> FindingView:
    return FindingView(
        ordinal=item.ordinal,
        rule_id=item.rule_id,
        rule_type=item.rule_type,
        title=item.title,
        severity=cast(Literal["INFO", "WARNING", "ERROR"], item.severity),
        outcome=item.outcome,
        expected_value=item.expected_value,
        actual_value=item.actual_value,
        evidence=item.evidence,
        advisory_evidence=item.advisory_evidence,
    )


def _run_view(run: ComplianceRun, findings: list[Finding], *, can_retry: bool) -> ComplianceRunView:
    failure = SAFE_FAILURES.get(run.failure_code or "")
    return ComplianceRunView(
        id=run.id,
        submission_version_id=run.submission_version_id,
        processing_run_id=run.processing_run_id,
        standard_version_id=run.standard_version_id,
        activation_id=run.activation_id,
        retry_of_run_id=run.retry_of_run_id,
        run_kind=cast(Literal["SUBMITTED", "PRE_SUBMISSION"], run.run_kind),
        status=cast(
            Literal["QUEUED", "PROCESSING", "COMPLETE", "FAILED", "NO_APPLICABLE_STANDARD"],
            run.status,
        ),
        binding_time=run.binding_time,
        engine_version=run.engine_version,
        input_digest=run.input_digest,
        failure=(
            None
            if failure is None
            else FailureView(
                code=run.failure_code or "evaluation_unavailable",
                message=failure[0],
                retryable=failure[1],
            )
        ),
        queued_at=run.queued_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
        findings=[_finding(item) for item in findings],
        can_retry=can_retry,
    )


def _correlation_id() -> UUID:
    current = current_correlation_id()
    return UUID(current) if current else uuid4()


@router.get(
    "/submission-versions/{version_id}/compliance-reports",
    response_model=ComplianceListView,
)
def compliance_reports_route(
    version_id: UUID, principal: Viewer, engine: EngineDependency
) -> ComplianceListView:
    with _transaction(engine, write=False) as connection:
        now = utc_now()
        access = submission_version_access(connection, principal, version_id, now=now)
        if access is None:
            raise ComplianceRuleError(404, "not_found", "The submission version was not found.")
        items = runs_for_version(connection, version_id)
        retried = {item.retry_of_run_id for item in items if item.retry_of_run_id is not None}
        views = [
            _run_view(
                item,
                findings_for_run(connection, item.id),
                can_retry=access.as_participant
                and item.status == "FAILED"
                and item.failure_retryable
                and item.id not in retried,
            )
            for item in items
        ]
    return ComplianceListView(submission_version_id=version_id, items=views)


@router.post(
    "/submission-versions/{version_id}/compliance-checks",
    response_model=ComplianceRunView,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_pre_submission_check_route(
    version_id: UUID,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> ComplianceRunView:
    now = utc_now()
    with _transaction(engine, write=True) as connection:
        access = submission_version_access(connection, principal, version_id, now=now)
        if access is None:
            raise ComplianceRuleError(404, "not_found", "The submission version was not found.")
        source = compliance_source(connection, version_id)
        if source is None:
            raise ComplianceRuleError(
                409, "extraction_not_complete", "A visible complete extraction is required."
            )
        if not access.as_participant:
            raise ComplianceRuleError(
                403, "forbidden", "Only an active lead or co-researcher may request this check."
            )
        if source.submitted_at is not None:
            raise ComplianceRuleError(
                409, "version_already_submitted", "Submitted versions are checked automatically."
            )
        run = queue_run(
            connection,
            version_id,
            kind="PRE_SUBMISSION",
            binding_time=now,
            requested_by=principal.user_id,
            idempotency_key=idempotency_key,
            correlation_id=_correlation_id(),
            now=now,
        )
        findings = findings_for_run(connection, run.id)
    response.headers["Location"] = f"/api/v1/compliance-runs/{run.id}"
    return _run_view(run, findings, can_retry=False)


@router.get("/compliance-runs/{run_id}", response_model=ComplianceRunView)
def compliance_run_route(
    run_id: UUID, principal: Viewer, engine: EngineDependency
) -> ComplianceRunView:
    with _transaction(engine, write=False) as connection:
        run = get_run(connection, run_id)
        if run is None:
            raise ComplianceRuleError(404, "not_found", "The compliance run was not found.")
        access = submission_version_access(
            connection, principal, run.submission_version_id, now=utc_now()
        )
        if access is None:
            raise ComplianceRuleError(404, "not_found", "The compliance run was not found.")
        findings = findings_for_run(connection, run.id)
        can_retry = (
            access.as_participant
            and run.status == "FAILED"
            and run.failure_retryable
            and not was_retried(connection, run.id)
        )
    return _run_view(run, findings, can_retry=can_retry)


@router.post(
    "/compliance-runs/{run_id}/retries",
    response_model=ComplianceRunView,
    status_code=status.HTTP_202_ACCEPTED,
)
def retry_compliance_route(
    run_id: UUID,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> ComplianceRunView:
    with _transaction(engine, write=True) as connection:
        run = queue_retry(
            connection,
            principal,
            run_id,
            idempotency_key=idempotency_key,
            correlation_id=_correlation_id(),
            now=utc_now(),
        )
    response.headers["Location"] = f"/api/v1/compliance-runs/{run.id}"
    return _run_view(run, [], can_retry=False)
