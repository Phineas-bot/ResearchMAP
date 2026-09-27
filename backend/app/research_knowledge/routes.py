from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import Engine

from app.identity.public import (
    Capability,
    Principal,
    database_engine,
    require_any_capability,
    utc_now,
)
from app.intelligence.model import BASELINE_MODEL, ModelSpec
from app.research_knowledge.checks import (
    CheckReport,
    CheckRuleError,
    CheckSummary,
    IndexIdentity,
    MatchReport,
    check_report,
    check_summary,
    latest_checks,
    request_check,
)
from app.system.problems import ApplicationProblem

router = APIRouter()

EngineDependency = Annotated[Engine, Depends(database_engine)]
# Researchers check their own proposals; Department Coordinators check submitted ones.
CheckUser = Annotated[
    Principal,
    Depends(require_any_capability(Capability.WORKSPACE_RESEARCH, Capability.WORKSPACE_DEPARTMENT)),
]
_RULE_STATUS = {"not_found": status.HTTP_404_NOT_FOUND, "invalid": 422}
MAX_PROPOSALS = 50


@contextmanager
def rules() -> Generator[None]:
    try:
        yield
    except CheckRuleError as error:
        raise ApplicationProblem(_RULE_STATUS[error.kind], error.code, error.message) from error


def _active_index(request: Request) -> IndexIdentity:
    spec: ModelSpec = getattr(request.app.state, "overlap_model", BASELINE_MODEL)
    return IndexIdentity.of(spec)


class PersonView(BaseModel):
    id: UUID
    display_name: str


class ModelView(BaseModel):
    name: str
    revision: str
    weights_sha256: str
    dimensions: int


class CorpusView(BaseModel):
    definition: str
    size: int
    digest: str
    department_name: str | None


class ProvenanceView(BaseModel):
    model: ModelView
    preprocessing_version: str
    ranking_version: str
    corpus: CorpusView
    started_at: datetime


class CheckSummaryView(BaseModel):
    id: UUID
    proposal_id: UUID
    version_id: UUID
    version_number: int
    scope: Literal["owner", "department"]
    origin: Literal["request", "submission"]
    state: Literal["queued", "running", "completed", "failed"]
    out_of_date: bool
    reference_version_number: int
    requested_at: datetime
    requested_by: PersonView | None
    completed_at: datetime | None
    failure_reference: str | None
    provenance: ProvenanceView | None


class EvidenceGroupView(BaseModel):
    similarity: float | None
    shared_terms: list[str]


class MatchView(BaseModel):
    ordinal: int
    proposal_id: UUID
    version_id: UUID
    version_number: int
    title: str
    researcher_name: str | None
    research_type: str
    same_research_type: bool
    status: str
    submitted_at: datetime | None
    saved_at: datetime
    excerpt: str
    topic: EvidenceGroupView
    method: EvidenceGroupView
    shared_keywords: list[str]
    score: float


class CheckReportView(CheckSummaryView):
    matches: list[MatchView]
    earlier_runs: list[CheckSummaryView]


class LatestCheckView(BaseModel):
    proposal_id: UUID
    latest: CheckSummaryView | None


class LatestChecksView(BaseModel):
    items: list[LatestCheckView]


def _summary(summary: CheckSummary) -> CheckSummaryView:
    provenance = summary.provenance
    return CheckSummaryView(
        id=summary.id,
        proposal_id=summary.proposal_id,
        version_id=summary.version_id,
        version_number=summary.version_number,
        scope="owner" if summary.scope == "owner" else "department",
        origin="request" if summary.origin == "request" else "submission",
        state=summary.state,
        out_of_date=summary.out_of_date,
        reference_version_number=summary.reference_version_number,
        requested_at=summary.requested_at,
        requested_by=None
        if summary.requested_by is None
        else PersonView(id=summary.requested_by.id, display_name=summary.requested_by.display_name),
        completed_at=summary.completed_at,
        failure_reference=summary.failure_reference,
        provenance=None
        if provenance is None
        else ProvenanceView(
            model=ModelView(
                name=provenance.index.model_name,
                revision=provenance.index.model_revision,
                weights_sha256=provenance.index.weights_sha256,
                dimensions=provenance.index.dimensions,
            ),
            preprocessing_version=provenance.index.preprocessing_version,
            ranking_version=provenance.ranking_version,
            corpus=CorpusView(
                definition=provenance.corpus_definition,
                size=provenance.corpus_size,
                digest=provenance.corpus_digest,
                department_name=provenance.department_name,
            ),
            started_at=provenance.started_at,
        ),
    )


def _match(match: MatchReport) -> MatchView:
    return MatchView(
        ordinal=match.ordinal,
        proposal_id=match.proposal_id,
        version_id=match.version_id,
        version_number=match.version_number,
        title=match.title,
        researcher_name=match.researcher_name,
        research_type=match.research_type,
        same_research_type=match.same_research_type,
        status=match.status,
        submitted_at=match.submitted_at,
        saved_at=match.saved_at,
        excerpt=match.excerpt,
        topic=EvidenceGroupView(
            similarity=match.topic.similarity, shared_terms=list(match.topic.shared_terms)
        ),
        method=EvidenceGroupView(
            similarity=match.method.similarity, shared_terms=list(match.method.shared_terms)
        ),
        shared_keywords=list(match.shared_keywords),
        score=match.score,
    )


def _report(report: CheckReport) -> CheckReportView:
    summary = _summary(report.summary)
    return CheckReportView(
        **summary.model_dump(),
        matches=[_match(match) for match in report.matches],
        earlier_runs=[_summary(run) for run in report.earlier_runs],
    )


@router.post(
    "/proposal-versions/{version_id}/analyses",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=CheckSummaryView,
)
def start_check(
    version_id: UUID,
    principal: CheckUser,
    engine: EngineDependency,
    request: Request,
    response: Response,
) -> CheckSummaryView:
    """Queue a related-work check of this revision, or return the one still pending."""
    active = _active_index(request)
    with rules(), engine.begin() as connection:
        analysis_id, created = request_check(connection, principal, version_id, now=utc_now())
        summary = check_summary(connection, principal, version_id, analysis_id, active=active)
    if not created:
        response.status_code = status.HTTP_200_OK
    return _summary(summary)


@router.get("/proposal-versions/{version_id}/analysis", response_model=CheckReportView)
def read_check(
    version_id: UUID, principal: CheckUser, engine: EngineDependency, request: Request
) -> CheckReportView:
    """The latest check of this revision in the caller's scope, with its evidence."""
    with rules(), engine.connect() as connection:
        return _report(
            check_report(connection, principal, version_id, active=_active_index(request))
        )


@router.get("/proposal-analyses", response_model=LatestChecksView)
def read_latest_checks(
    principal: CheckUser,
    engine: EngineDependency,
    request: Request,
    proposal_id: Annotated[list[UUID], Query(min_length=1, max_length=MAX_PROPOSALS)],
) -> LatestChecksView:
    """The latest check of each listed proposal the caller may open, in their scope."""
    with engine.connect() as connection:
        latest = latest_checks(
            connection, principal, list(dict.fromkeys(proposal_id)), active=_active_index(request)
        )
    return LatestChecksView(
        items=[
            LatestCheckView(
                proposal_id=proposal,
                latest=None if summary is None else _summary(summary),
            )
            for proposal, summary in latest.items()
        ]
    )
