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
from app.quality_integrity import similarity_v2
from app.quality_integrity.paraphrase import coverage, group_by_source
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


class LocationView(BaseModel):
    page_number: int | None
    start_offset: int
    end_offset: int


class ExplanationView(BaseModel):
    """An AI explanation of one pair: advisory, cited, with where it came from."""

    status: Literal["COMPLETE", "UNAVAILABLE"]
    text: str | None
    citations: list[str]
    unavailable_reason: str | None
    provider: str | None
    model: str | None
    policy_version: str | None
    egress: str | None
    created_at: datetime
    advisory: Literal["AI_EXPLANATION_ADVISORY_ONLY"] = "AI_EXPLANATION_ADVISORY_ONLY"


class PairView(BaseModel):
    ordinal: int
    label: Literal["verbatim", "paraphrase", "related_topic"]
    word_overlap: float
    cosine: float
    confirmation_score: float | None
    entailment_score: float | None
    target_language: str
    source_language: str
    target_text: str
    source_text: str
    target_location: LocationView
    source_location: LocationView
    source_submission_version_id: UUID
    target_file_url: str
    source_file_url: str
    explanation: ExplanationView | None


class SourceGroupView(BaseModel):
    """One source project: its strongest label, coverage, and the pairs shown."""

    research_work_id: UUID
    title: str
    research_type: str
    same_research_work: bool
    strongest_label: Literal["verbatim", "paraphrase", "related_topic"]
    coverage: float
    pair_count: int
    pairs: list[PairView]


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
    # v1 (submission-chunk-cosine-v1): chunk matches. Empty for v2 reports.
    matches: list[MatchView]
    # v2 (submission-paraphrase-v2, RM-106): computed from the pairs this viewer may see.
    coverage: float | None = None
    # Of that coverage, the share inside Verbatim pairs and the rest inside Paraphrase.
    coverage_by_label: dict[str, float] | None = None
    compared_characters: int | None = None
    sources: list[SourceGroupView] = []
    stage_timings: dict[str, Any] | None = None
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


def _explanation(item: similarity_v2.Explanation | None) -> ExplanationView | None:
    if item is None:
        return None
    return ExplanationView(
        status=cast(Any, item.status),
        text=item.explanation,
        citations=item.citations,
        unavailable_reason=item.unavailable_reason,
        provider=item.provenance.get("provider"),
        model=item.provenance.get("model"),
        policy_version=item.provenance.get("policy_version"),
        egress=item.provenance.get("egress"),
        created_at=item.created_at,
    )


def _location(values: dict[str, int | None]) -> LocationView:
    return LocationView(
        page_number=values["page_number"],
        start_offset=int(values["start_offset"] or 0),
        end_offset=int(values["end_offset"] or 0),
    )


def _sources(
    connection: Connection,
    principal: Principal,
    report: SimilarityReport,
    target_work_id: UUID,
    *,
    now: datetime,
) -> tuple[list[SourceGroupView], float, dict[str, float]]:
    """Groups and coverage from visible pairs only: hidden sources change no number."""
    works: dict[UUID, tuple[str, str] | None] = {}
    visible: list[similarity_v2.PieceMatch] = []
    for item in similarity_v2.piece_matches_for_report(connection, report.id):
        version_id = item.source_submission_version_id
        if version_id not in works:
            access = submission_version_access(connection, principal, version_id, now=now)
            works[version_id] = None if access is None else (access.title, access.research_type)
        if works[version_id] is not None:
            visible.append(item)
    compared = report.compared_characters or 0
    explanations = similarity_v2.explanations_for_report(connection, report.id)
    by_ordinal = {item.ordinal: item for item in visible}
    groups: list[SourceGroupView] = []
    for group in group_by_source([item.labelled() for item in visible], compared):
        shown = [by_ordinal[ordinal] for ordinal in group.shown]
        title, research_type = works[shown[0].source_submission_version_id] or ("", "")
        groups.append(
            SourceGroupView(
                research_work_id=UUID(group.source_research_work_id),
                title=title,
                research_type=research_type,
                same_research_work=UUID(group.source_research_work_id) == target_work_id,
                strongest_label=group.strongest,
                coverage=group.coverage,
                pair_count=group.pair_count,
                pairs=[
                    PairView(
                        ordinal=item.ordinal,
                        label=item.label,
                        word_overlap=item.word_overlap,
                        cosine=item.cosine,
                        confirmation_score=item.confirmation_score,
                        entailment_score=item.entailment_score,
                        target_language=item.target_language,
                        source_language=item.source_language,
                        target_text=item.target_text,
                        source_text=item.source_text,
                        target_location=_location(item.target_location),
                        source_location=_location(item.source_location),
                        source_submission_version_id=item.source_submission_version_id,
                        target_file_url=(
                            f"/api/v1/submission-versions/{report.submission_version_id}/file"
                        ),
                        source_file_url=(
                            f"/api/v1/submission-versions/{item.source_submission_version_id}/file"
                        ),
                        explanation=_explanation(explanations.get(item.ordinal)),
                    )
                    for item in shown
                ],
            )
        )
    labelled = [item.labelled() for item in visible]
    overall = coverage(labelled, compared)
    verbatim = coverage([item for item in labelled if item.label == "verbatim"], compared)
    by_label = {"verbatim": verbatim, "paraphrase": round(max(0.0, overall - verbatim), 4)}
    return groups, overall, by_label


def _view(
    connection: Connection,
    principal: Principal,
    report: SimilarityReport,
    *,
    can_rerun: bool,
    now: datetime,
) -> SimilarityReportView:
    corpus = corpus_provenance(connection, report.corpus_version_id)
    v2 = report.algorithm_version == similarity_v2.ALGORITHM_VERSION
    matches = [] if v2 else _authorized_matches(connection, principal, report, now=now)
    sources: list[SourceGroupView] = []
    covered: float | None = None
    by_label: dict[str, float] | None = None
    if v2 and report.status == "COMPLETE":
        target = submission_version_access(
            connection, principal, report.submission_version_id, now=now
        )
        assert target is not None
        sources, covered, by_label = _sources(
            connection, principal, report, target.research_work_id, now=now
        )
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
        coverage=covered,
        coverage_by_label=by_label,
        compared_characters=report.compared_characters,
        sources=sources,
        stage_timings=report.stage_timings,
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
