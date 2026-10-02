"""HTTP surface for evidence-linked AI assistance (RM-081)."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Connection, Engine

from app.identity.public import (
    Principal,
    database_engine,
    display_names,
    require_principal,
    utc_now,
)
from app.integrations.public import AIGateway
from app.research_knowledge.assistance import (
    AssistanceReport,
    AssistanceRuleError,
    AssistanceState,
    assistance_state,
    related_work_reports,
    request_related_work,
    request_version_assistance,
    version_reports,
)
from app.system.problems import ApplicationProblem

router = APIRouter()
EngineDependency = Annotated[Engine, Depends(database_engine)]
Viewer = Annotated[Principal, Depends(require_principal)]
IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=8, max_length=100, pattern=r"^[!-~]+$")
]
_RULE_STATUS = {"not_found": 404, "conflict": 409, "invalid": 422}


def ai_gateway(request: Request) -> AIGateway:
    return request.app.state.ai_gateway


Gateway = Annotated[AIGateway, Depends(ai_gateway)]


class VersionAssistanceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: Literal["SUMMARY", "METADATA", "RESEARCH_AREAS", "VERSION_CHANGES"]
    compared_version_id: UUID | None = None


class RelatedWorkBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    related_work_id: UUID


class StatusView(BaseModel):
    state: AssistanceState
    provider: str | None
    model: str | None


class PersonView(BaseModel):
    id: UUID
    display_name: str


class EvidenceView(BaseModel):
    reference: str
    version_number: int
    page_number: int | None
    start_offset: int
    end_offset: int
    excerpt: str


class ResearchAreaView(BaseModel):
    id: UUID
    name: str


class ClaimView(BaseModel):
    kind: Literal["SUMMARY", "METADATA", "RESEARCH_AREA", "VERSION_CHANGES", "EXPLANATION"]
    text: str | None
    field: Literal["TITLE", "ABSTRACT", "KEYWORDS"] | None
    keywords: list[str] | None
    research_area: ResearchAreaView | None
    confidence: Literal["explicit", "inferred", "uncertain"] | None
    support: Literal["SUPPORTED", "UNSUPPORTED"]
    unsupported_reason: (
        Literal["NO_DOCUMENT_EVIDENCE", "VALUE_NOT_IN_CITED_PASSAGE", "NOT_FOUND_IN_DOCUMENT"]
        | None
    )
    evidence: list[EvidenceView]


class ProvenanceView(BaseModel):
    provider: str
    provider_locality: str
    model: str
    model_revision: str
    prompt_template_id: str
    prompt_template_version: int
    policy_version: str
    output_schema: str
    output_schema_version: int
    attempts: int


class PassagesView(BaseModel):
    used: int
    total: int


class RelatedWorkView(BaseModel):
    id: UUID
    title: str


class ReportView(BaseModel):
    id: UUID
    task: Literal["SUMMARY", "METADATA", "RESEARCH_AREAS", "VERSION_CHANGES", "RELATED_WORK"]
    status: Literal["QUEUED", "COMPLETE", "UNAVAILABLE", "NO_CHANGES"]
    unavailable_reason: str | None
    version_number: int
    compared_version_number: int | None
    related_work: RelatedWorkView | None
    requested_by: PersonView
    requested_at: datetime
    completed_at: datetime | None
    claims: list[ClaimView]
    provenance: ProvenanceView | None
    passages: PassagesView | None
    stale: bool
    stale_reasons: list[
        Literal[
            "NEWER_VERSION", "SOURCE_CHANGED", "MODEL_CHANGED", "PROMPT_CHANGED", "TAXONOMY_CHANGED"
        ]
    ]
    limitations: list[str]


class ReportList(BaseModel):
    state: AssistanceState
    items: list[ReportView]


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except AssistanceRuleError as error:
        raise ApplicationProblem(_RULE_STATUS[error.kind], error.code, error.message) from error


def _provenance(value: dict[str, Any] | None) -> ProvenanceView | None:
    if value is None:
        return None
    return ProvenanceView.model_validate(
        {name: value[name] for name in ProvenanceView.model_fields}
    )


def _views(connection: Connection, reports: list[AssistanceReport]) -> list[ReportView]:
    names = display_names(connection, {report.requested_by for report in reports})
    return [
        ReportView(
            id=report.id,
            task=report.task,  # type: ignore[arg-type]
            status=report.status,  # type: ignore[arg-type]
            unavailable_reason=report.unavailable_reason,
            version_number=report.version_number,
            compared_version_number=report.compared_version_number,
            related_work=(
                None
                if report.related_work_id is None
                else RelatedWorkView(
                    id=report.related_work_id, title=report.related_work_title or ""
                )
            ),
            requested_by=PersonView(
                id=report.requested_by, display_name=names.get(report.requested_by, "")
            ),
            requested_at=report.requested_at,
            completed_at=report.completed_at,
            claims=[ClaimView.model_validate(claim) for claim in report.claims],
            provenance=_provenance(report.provenance),
            passages=(
                None
                if report.passages_used is None or report.passages_total is None
                else PassagesView(used=report.passages_used, total=report.passages_total)
            ),
            stale=bool(report.stale_reasons),
            stale_reasons=list(report.stale_reasons),  # type: ignore[arg-type]
            limitations=report.limitations,
        )
        for report in reports
    ]


@router.get("/ai-assistance/status", response_model=StatusView)
def status_route(principal: Viewer, engine: EngineDependency, gateway: Gateway) -> StatusView:
    del principal
    health = gateway.health()
    with engine.connect() as connection:
        state = assistance_state(connection, gateway, now=utc_now())
    return StatusView(state=state, provider=health.provider, model=health.model)


@router.post(
    "/submission-versions/{version_id}/ai-assistance",
    response_model=ReportView,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_version_route(
    version_id: UUID,
    body: VersionAssistanceBody,
    principal: Viewer,
    engine: EngineDependency,
    gateway: Gateway,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> ReportView:
    now = utc_now()
    with _transaction(engine, write=True) as connection:
        report_id, created = request_version_assistance(
            connection,
            principal,
            gateway,
            version_id,
            task=body.task,
            compared_version_id=body.compared_version_id,
            idempotency_key=idempotency_key,
            now=now,
        )
        reports = version_reports(connection, principal, gateway, version_id, now=now)
        [view] = _views(connection, [report for report in reports if report.id == report_id])
    if not created:
        response.status_code = status.HTTP_200_OK
    return view


@router.get("/submission-versions/{version_id}/ai-assistance", response_model=ReportList)
def version_reports_route(
    version_id: UUID, principal: Viewer, engine: EngineDependency, gateway: Gateway
) -> ReportList:
    with _transaction(engine, write=False) as connection:
        reports = version_reports(connection, principal, gateway, version_id, now=utc_now())
        return ReportList(
            state=assistance_state(connection, gateway, now=utc_now()),
            items=_views(connection, reports),
        )


@router.post(
    "/research-works/{work_id}/ai-assistance/related-work",
    response_model=ReportView,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_related_work_route(
    work_id: UUID,
    body: RelatedWorkBody,
    principal: Viewer,
    engine: EngineDependency,
    gateway: Gateway,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> ReportView:
    now = utc_now()
    with _transaction(engine, write=True) as connection:
        report_id, created = request_related_work(
            connection,
            principal,
            gateway,
            work_id,
            related_work_id=body.related_work_id,
            idempotency_key=idempotency_key,
            now=now,
        )
        reports = related_work_reports(connection, principal, gateway, work_id, now=now)
        [view] = _views(connection, [report for report in reports if report.id == report_id])
    if not created:
        response.status_code = status.HTTP_200_OK
    return view


@router.get("/research-works/{work_id}/ai-assistance/related-work", response_model=ReportList)
def related_work_reports_route(
    work_id: UUID, principal: Viewer, engine: EngineDependency, gateway: Gateway
) -> ReportList:
    with _transaction(engine, write=False) as connection:
        reports = related_work_reports(connection, principal, gateway, work_id, now=utc_now())
        return ReportList(
            state=assistance_state(connection, gateway, now=utc_now()),
            items=_views(connection, reports),
        )
