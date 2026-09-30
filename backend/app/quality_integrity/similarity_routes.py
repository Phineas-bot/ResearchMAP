"""Visibility-preserving APIs for exact-version internal similarity evidence."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Any, Literal, cast
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Response, status
from pydantic import BaseModel
from sqlalchemy import Connection, Engine

from app.documents_submissions.public import submission_version_access
from app.governance_audit.public import record_audit
from app.identity.public import Principal, database_engine, require_principal, utc_now
from app.quality_integrity.similarity import (
    SAFE_FAILURES,
    SimilarityMatch,
    SimilarityReport,
    SimilarityRuleError,
    corpus_provenance,
    matches_for_report,
    queue_rerun,
    reports_for_version,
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
    except SimilarityRuleError as error:
        raise ApplicationProblem(error.status, error.code, error.message) from error


class FailureView(BaseModel):
    code: str
    message: str
    retryable: bool


class MatchView(BaseModel):
    ordinal: int
    score: float
    target_chunk_id: UUID
    source_chunk_id: UUID
    source_submission_version_id: UUID
    target_coordinates: dict[str, Any]
    source_coordinates: dict[str, Any]
    target_excerpt: str
    source_excerpt: str
    target_file_url: str
    source_file_url: str


class CorpusView(BaseModel):
    id: UUID
    definition: str
    digest: str
    exclusions: dict[str, Any]
    created_at: datetime


class SimilarityReportView(BaseModel):
    id: UUID
    submission_version_id: UUID
    processing_run_id: UUID
    corpus: CorpusView
    index_version_id: UUID | None
    rerun_of_report_id: UUID | None
    status: Literal["QUEUED", "PROCESSING", "COMPLETE", "FAILED"]
    algorithm_version: str
    configuration: dict[str, Any]
    configuration_digest: str
    input_digest: str
    failure: FailureView | None
    queued_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    runtime_ms: int | None
    matches: list[MatchView]
    can_rerun: bool


class SimilarityListView(BaseModel):
    submission_version_id: UUID
    advisory: Literal["HUMAN_REVIEW_EVIDENCE_NOT_MISCONDUCT_DECISION"]
    items: list[SimilarityReportView]


def _authorized_matches(
    connection: Connection,
    principal: Principal,
    report: SimilarityReport,
    *,
    now: datetime,
) -> list[SimilarityMatch]:
    # Omitting a hidden match also omits every count and identifier derived from it.
    return [
        item
        for item in matches_for_report(connection, report.id)
        if submission_version_access(
            connection, principal, item.source_submission_version_id, now=now
        )
        is not None
    ]


def _view(
    connection: Connection,
    principal: Principal,
    report: SimilarityReport,
    *,
    can_rerun: bool,
    now: datetime,
) -> SimilarityReportView:
    corpus = corpus_provenance(connection, report.corpus_version_id)
    matches = _authorized_matches(connection, principal, report, now=now)
    failure = SAFE_FAILURES.get(report.failure_code or "")
    return SimilarityReportView(
        id=report.id,
        submission_version_id=report.submission_version_id,
        processing_run_id=report.processing_run_id,
        corpus=CorpusView(
            id=corpus["id"],
            definition=str(corpus["definition"]),
            digest=str(corpus["digest"]),
            exclusions=dict(corpus["exclusions"]),
            created_at=corpus["created_at"],
        ),
        index_version_id=report.index_version_id,
        rerun_of_report_id=report.rerun_of_report_id,
        status=cast(Any, report.status),
        algorithm_version=report.algorithm_version,
        configuration=report.configuration,
        configuration_digest=report.configuration_digest,
        input_digest=report.input_digest,
        failure=(
            None
            if failure is None
            else FailureView(
                code=report.failure_code or "analysis_unavailable",
                message=failure[0],
                retryable=failure[1],
            )
        ),
        queued_at=report.queued_at,
        started_at=report.started_at,
        completed_at=report.completed_at,
        runtime_ms=(
            None
            if report.started_at is None or report.completed_at is None
            else max(0, int((report.completed_at - report.started_at).total_seconds() * 1000))
        ),
        matches=[
            MatchView(
                ordinal=item.ordinal,
                score=item.score,
                target_chunk_id=item.target_chunk_id,
                source_chunk_id=item.source_chunk_id,
                source_submission_version_id=item.source_submission_version_id,
                target_coordinates=item.target_coordinates,
                source_coordinates=item.source_coordinates,
                target_excerpt=item.target_excerpt,
                source_excerpt=item.source_excerpt,
                target_file_url=(
                    f"/api/v1/submission-versions/{report.submission_version_id}/file"
                ),
                source_file_url=(
                    f"/api/v1/submission-versions/{item.source_submission_version_id}/file"
                ),
            )
            for item in matches
        ],
        can_rerun=can_rerun,
    )


def _can_rerun(access: Any, reports: list[SimilarityReport]) -> bool:
    return bool(
        reports
        and reports[0].status in {"COMPLETE", "FAILED"}
        and (
            access.as_participant
            or access.audience in {"supervisor", "examiner", "faculty_administrator"}
        )
    )


@router.get(
    "/submission-versions/{version_id}/similarity-reports",
    response_model=SimilarityListView,
)
def similarity_reports_route(
    version_id: UUID, principal: Viewer, engine: EngineDependency
) -> SimilarityListView:
    with _transaction(engine, write=False) as connection:
        now = utc_now()
        access = submission_version_access(connection, principal, version_id, now=now)
        if access is None:
            raise SimilarityRuleError(404, "not_found", "The submission version was not found.")
        reports = reports_for_version(connection, version_id)
        rerunnable = _can_rerun(access, reports)
        items = [
            _view(connection, principal, item, can_rerun=rerunnable, now=now) for item in reports
        ]
    return SimilarityListView(
        submission_version_id=version_id,
        advisory="HUMAN_REVIEW_EVIDENCE_NOT_MISCONDUCT_DECISION",
        items=items,
    )


def _correlation_id() -> UUID:
    current = current_correlation_id()
    return UUID(current) if current else uuid4()


@router.post(
    "/submission-versions/{version_id}/similarity-runs",
    response_model=SimilarityReportView,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_similarity_rerun_route(
    version_id: UUID,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> SimilarityReportView:
    with _transaction(engine, write=True) as connection:
        now = utc_now()
        report, created = queue_rerun(
            connection,
            principal,
            version_id,
            idempotency_key=idempotency_key,
            correlation_id=_correlation_id(),
            now=now,
        )
        access = submission_version_access(connection, principal, version_id, now=now)
        assert access is not None
        if created:
            record_audit(
                connection,
                action="similarity.rerun_requested",
                resource_type="similarity_report",
                resource_id=report.id,
                actor_user_id=principal.user_id,
                actor_role=principal.active_role.role_code if principal.active_role else None,
                occurred_at=now,
                details={
                    "submission_version_id": str(version_id),
                    "rerun_of_report_id": str(report.rerun_of_report_id),
                },
            )
        view = _view(connection, principal, report, can_rerun=False, now=now)
    if not created:
        response.status_code = status.HTTP_200_OK
    return view


__all__ = ["router"]
