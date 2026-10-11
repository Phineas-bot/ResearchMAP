"""Reviewer queue, exact evidence panels and append-only decision endpoint."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Any, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine

from app.identity.public import Principal, database_engine, require_principal, utc_now
from app.research_lifecycle.public import WorkflowRuleError, parse_semester
from app.review_supervision.submission_reviews import (
    ReviewCase,
    ReviewDecision,
    ReviewRuleError,
    decide,
    get_case,
    list_cases,
)
from app.system.problems import ApplicationProblem

router = APIRouter()
ResearchTypeFilter = Literal["BSC_PROJECT", "MASTERS_THESIS", "FACULTY_RESEARCH"]
EngineDependency = Annotated[Engine, Depends(database_engine)]
Viewer = Annotated[Principal, Depends(require_principal)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=100)]


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except ReviewRuleError as error:
        raise ApplicationProblem(error.status, error.code, error.message, error.details) from error
    except WorkflowRuleError as error:
        statuses = {"not_found": 404, "forbidden": 403, "conflict": 409, "invalid": 422}
        raise ApplicationProblem(
            statuses[error.kind], error.code, error.message, error.details
        ) from error


class WorkView(BaseModel):
    id: UUID
    title: str
    research_type: str
    # RM-105: the work's semester id; None for imported and older works.
    semester_id: UUID | None = None


class WorkflowView(BaseModel):
    instance_id: UUID
    revision: int
    stage: str
    responsible_role: str


class SourceVersionView(BaseModel):
    id: UUID
    submission_id: UUID
    version_number: int
    filename: str
    media_type: str
    size_bytes: int
    sha256: str
    submitted_at: datetime
    file_url: str
    # Opens the file in the browser; only PDF versions have one (RM-103).
    view_url: str | None


class PanelView(BaseModel):
    status: Literal["PENDING", "AVAILABLE", "UNAVAILABLE"]
    reason: str | None = None
    run_id: UUID | None = None
    run_status: str | None = None
    standard_version_id: UUID | None = None
    findings: list[dict[str, Any]] | None = None


class UnavailablePanelView(BaseModel):
    status: Literal["UNAVAILABLE"]
    reason: str


class SimilarityPanelView(BaseModel):
    status: Literal["PENDING", "AVAILABLE", "UNAVAILABLE"]
    reason: str | None = None
    report_id: UUID | None = None
    run_status: str | None = None
    corpus_version_id: UUID | None = None
    corpus_definition: str | None = None
    corpus_digest: str | None = None
    algorithm_version: str | None = None
    configuration_digest: str | None = None
    exclusions: dict[str, Any]
    matches: list[dict[str, Any]]


class EvidenceView(BaseModel):
    compliance: PanelView
    similarity: SimilarityPanelView
    ai_risk: UnavailablePanelView


class DecisionView(BaseModel):
    id: UUID
    review_case_id: UUID
    sequence: int
    outcome: Literal["APPROVE", "REQUEST_CORRECTIONS", "ESCALATE"]
    rationale: str
    actor_user_id: UUID
    actor_role: str
    source_version_id: UUID
    workflow_transition: str | None
    workflow_revision_before: int
    workflow_revision_after: int | None
    evidence_snapshot: dict[str, Any]
    decided_at: datetime


class CaseSummaryView(BaseModel):
    id: UUID
    status: Literal["OPEN", "ESCALATED", "DECIDED"]
    research_work: WorkView
    workflow: WorkflowView
    source_version: SourceVersionView
    can_decide: bool
    created_at: datetime


class CaseDetailView(CaseSummaryView):
    evidence: EvidenceView
    decisions: list[DecisionView]
    allowed_outcomes: list[Literal["APPROVE", "REQUEST_CORRECTIONS", "ESCALATE"]]


class CaseListView(BaseModel):
    items: list[CaseSummaryView]


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["APPROVE", "REQUEST_CORRECTIONS", "ESCALATE"]
    rationale: str = Field(max_length=10000)
    workflow_revision: int = Field(ge=0)


def _source(case: ReviewCase) -> SourceVersionView:
    source = case.source
    return SourceVersionView(
        id=source.submission_version_id,
        submission_id=source.submission_id,
        version_number=source.version_number,
        filename=source.filename,
        media_type=source.media_type,
        size_bytes=source.size_bytes,
        sha256=source.sha256,
        submitted_at=source.bound_at,
        file_url=f"/api/v1/submission-versions/{source.submission_version_id}/file",
        view_url=f"/api/v1/submission-versions/{source.submission_version_id}/view"
        if source.media_type == "application/pdf"
        else None,
    )


def _summary(case: ReviewCase) -> CaseSummaryView:
    return CaseSummaryView(
        id=case.id,
        status=case.status,
        research_work=WorkView(
            id=case.context.research_work_id,
            title=case.context.title,
            research_type=case.context.research_type,
            semester_id=case.context.semester_id,
        ),
        workflow=WorkflowView(
            instance_id=case.context.workflow_instance_id,
            revision=case.context.current_revision,
            stage=case.context.stage,
            responsible_role=case.context.responsible,
        ),
        source_version=_source(case),
        can_decide=case.can_decide,
        created_at=case.created_at,
    )


def _decision_view(item: ReviewDecision, version_id: UUID) -> DecisionView:
    return DecisionView(
        id=item.id,
        review_case_id=item.review_case_id,
        sequence=item.sequence,
        outcome=cast(Any, item.outcome),
        rationale=item.rationale,
        actor_user_id=item.actor_user_id,
        actor_role=item.actor_role,
        source_version_id=version_id,
        workflow_transition=item.workflow_transition,
        workflow_revision_before=item.workflow_revision_before,
        workflow_revision_after=item.workflow_revision_after,
        evidence_snapshot=item.evidence_snapshot,
        decided_at=item.decided_at,
    )


def _detail(case: ReviewCase) -> CaseDetailView:
    summary = _summary(case)
    compliance = case.compliance
    similarity = case.similarity
    return CaseDetailView(
        **summary.model_dump(),
        evidence=EvidenceView(
            compliance=PanelView(
                status=compliance.status,
                reason=compliance.reason,
                run_id=compliance.run_id,
                run_status=compliance.run_status,
                standard_version_id=compliance.standard_version_id,
                findings=list(compliance.findings),
            ),
            similarity=SimilarityPanelView(
                status=similarity.status,
                reason=similarity.reason,
                report_id=similarity.report_id,
                run_status=similarity.run_status,
                corpus_version_id=similarity.corpus_version_id,
                corpus_definition=similarity.corpus_definition,
                corpus_digest=similarity.corpus_digest,
                algorithm_version=similarity.algorithm_version,
                configuration_digest=similarity.configuration_digest,
                exclusions=similarity.exclusions,
                matches=list(similarity.matches),
            ),
            ai_risk=UnavailablePanelView(status="UNAVAILABLE", reason="NOT_IMPLEMENTED"),
        ),
        decisions=[
            _decision_view(item, case.source.submission_version_id) for item in case.decisions
        ],
        allowed_outcomes=(
            []
            if not case.can_decide
            else ["APPROVE", "REQUEST_CORRECTIONS"]
            if case.status == "ESCALATED"
            else ["APPROVE", "REQUEST_CORRECTIONS", "ESCALATE"]
        ),
    )


@router.get("/submission-reviews", response_model=CaseListView)
def review_queue_route(
    principal: Viewer,
    engine: EngineDependency,
    research_type: ResearchTypeFilter | None = None,
    semester: Annotated[str | None, Query(max_length=36)] = None,
) -> CaseListView:
    with _transaction(engine, write=False) as connection:
        cases = list_cases(
            connection,
            principal,
            now=utc_now(),
            research_type=research_type,
            semester=parse_semester(semester),
        )
        return CaseListView(items=[_summary(item) for item in cases])


@router.get("/submission-reviews/{case_id}", response_model=CaseDetailView)
def review_detail_route(
    case_id: UUID, principal: Viewer, engine: EngineDependency
) -> CaseDetailView:
    with _transaction(engine, write=False) as connection:
        return _detail(get_case(connection, principal, case_id, now=utc_now()))


@router.post(
    "/submission-reviews/{case_id}/decisions",
    response_model=DecisionView,
    status_code=status.HTTP_201_CREATED,
)
def decide_review_route(
    case_id: UUID,
    body: DecisionRequest,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> DecisionView:
    with _transaction(engine, write=True) as connection:
        item, created = decide(
            connection,
            principal,
            case_id,
            outcome=body.outcome,
            rationale=body.rationale,
            workflow_revision=body.workflow_revision,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        case = get_case(connection, principal, case_id, now=utc_now())
    if not created:
        response.status_code = status.HTTP_200_OK
    return _decision_view(item, case.source.submission_version_id)
