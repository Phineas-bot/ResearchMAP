"""Governed research coverage API backed only by authorized PostgreSQL rows."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import Connection, Engine

from app.identity.public import Principal, database_engine, require_principal, utc_now
from app.research_knowledge.coverage import (
    INTERNAL_ONLY,
    METRIC_ID,
    MINIMUM_GROUP_SIZE,
    SUPPRESSION_POLICY,
    CoverageBucket,
    CoverageFilters,
    CoverageResult,
    CoverageRuleError,
    Dimension,
    DrillDownResult,
    coverage,
    drill_down,
)
from app.research_lifecycle.public import parse_semester
from app.system.problems import ApplicationProblem

router = APIRouter()
EngineDependency = Annotated[Engine, Depends(database_engine)]
Viewer = Annotated[Principal, Depends(require_principal)]


@contextmanager
def coverage_read(engine: Engine) -> Generator[Connection]:
    try:
        with engine.connect() as connection:
            yield connection
    except CoverageRuleError as error:
        raise ApplicationProblem(error.status, error.code, error.message) from error


class MetricView(BaseModel):
    id: Literal["research_work_count_v1"]
    name: str
    definition: str
    source: Literal["POSTGRESQL"]
    missing_data: str


class SuppressionPolicyView(BaseModel):
    id: Literal["coverage-suppression-v1"]
    minimum_group_size: int
    primary_rule: str
    secondary_rule: str


class FilterView(BaseModel):
    recorded_year: int | None
    department_id: UUID | None
    research_type: str | None
    semester: str | None = None
    workflow_status: str | None
    research_area: str | None
    technology: str | None
    publication_status: str | None


class BucketView(BaseModel):
    key: str
    label: str
    count: int | None
    suppression: Literal["VISIBLE", "PRIMARY", "SECONDARY"]
    drill_down_available: bool


class FilterOptionView(BaseModel):
    key: str
    label: str


class CoverageView(BaseModel):
    metric: MetricView
    suppression_policy: SuppressionPolicyView
    visibility: Literal["AUTHORIZED_GOVERNANCE_SCOPE_ONLY"]
    dimension: Dimension
    applied_filters: FilterView
    population_total: int | None
    buckets: list[BucketView]
    filter_options: dict[str, list[FilterOptionView]]
    as_of: datetime
    interpretation: str


class DrillDownItemView(BaseModel):
    research_work_id: UUID
    title: str
    research_type: str
    status: str
    department_id: UUID
    department_name: str
    recorded_year: int
    research_work_url: str


class DrillDownView(BaseModel):
    metric: MetricView
    visibility: Literal["AUTHORIZED_GOVERNANCE_SCOPE_ONLY"]
    dimension: Dimension
    bucket: BucketView
    applied_filters: FilterView
    total: int
    items: list[DrillDownItemView]
    limit: int
    offset: int
    as_of: datetime


def _metric() -> MetricView:
    return MetricView(
        id=METRIC_ID,
        name="Recorded research works",
        definition="Distinct ResearchWorks visible to the active governance role.",
        source="POSTGRESQL",
        missing_data="Works without a verified area or technology appear as Unclassified.",
    )


def _policy() -> SuppressionPolicyView:
    return SuppressionPolicyView(
        id=SUPPRESSION_POLICY,
        minimum_group_size=MINIMUM_GROUP_SIZE,
        primary_rule="Non-zero groups below the minimum expose no count or records.",
        secondary_rule="The smallest remaining group is hidden to prevent direct subtraction.",
    )


def _filters(value: CoverageFilters) -> FilterView:
    return FilterView(
        recorded_year=value.recorded_year,
        department_id=value.department_id,
        research_type=value.research_type,
        semester=value.semester,
        workflow_status=value.workflow_status,
        research_area=value.research_area,
        technology=value.technology,
        publication_status=value.publication_status,
    )


def _bucket(value: CoverageBucket) -> BucketView:
    return BucketView(
        key=value.key,
        label=value.label,
        count=value.count,
        suppression=value.suppression,
        drill_down_available=value.drill_down_available,
    )


def _coverage_view(result: CoverageResult) -> CoverageView:
    return CoverageView(
        metric=_metric(),
        suppression_policy=_policy(),
        visibility="AUTHORIZED_GOVERNANCE_SCOPE_ONLY",
        dimension=result.dimension,
        applied_filters=_filters(result.filters),
        population_total=result.population_total,
        buckets=[_bucket(bucket) for bucket in result.buckets],
        filter_options={
            dimension: [FilterOptionView(key=item.key, label=item.label) for item in items]
            for dimension, items in result.filter_options.items()
        },
        as_of=result.as_of,
        interpretation=(
            "Descriptive recorded patterns only. These values do not identify research gaps, "
            "quality, compliance, misconduct or staff performance."
        ),
    )


def _drill_view(result: DrillDownResult) -> DrillDownView:
    return DrillDownView(
        metric=_metric(),
        visibility="AUTHORIZED_GOVERNANCE_SCOPE_ONLY",
        dimension=result.dimension,
        bucket=_bucket(result.bucket),
        applied_filters=_filters(result.filters),
        total=result.total,
        items=[
            DrillDownItemView(
                research_work_id=item.research_work_id,
                title=item.title,
                research_type=item.research_type,
                status=item.status,
                department_id=item.department_id,
                department_name=item.department_name,
                recorded_year=item.recorded_year,
                research_work_url=f"/research-works/{item.research_work_id}",
            )
            for item in result.items
        ],
        limit=result.limit,
        offset=result.offset,
        as_of=result.as_of,
    )


def _requested_filters(
    *,
    recorded_year: int | None,
    department_id: UUID | None,
    research_type: str | None,
    semester: str | None,
    workflow_status: str | None,
    research_area: str | None,
    technology: str | None,
    publication_status: str | None,
) -> CoverageFilters:
    if research_type is not None and research_type not in {
        "BSC_PROJECT",
        "MASTERS_THESIS",
        "FACULTY_RESEARCH",
    }:
        raise ApplicationProblem(422, "invalid_research_type", "The research type is invalid.")
    chosen = parse_semester(semester)
    semester_key = None if chosen is None else str(chosen)
    if workflow_status is not None and workflow_status not in {"active", "completed", "archived"}:
        raise ApplicationProblem(422, "invalid_workflow_status", "The workflow status is invalid.")
    if publication_status is not None and publication_status != INTERNAL_ONLY:
        raise ApplicationProblem(
            422,
            "invalid_publication_status",
            "Only internal-only status is available before governed publication is implemented.",
        )
    return CoverageFilters(
        recorded_year=recorded_year,
        department_id=department_id,
        research_type=research_type,
        semester=semester_key,
        workflow_status=workflow_status,
        research_area=research_area,
        technology=technology,
        publication_status=publication_status,
    )


@router.get("/analytics/coverage", response_model=CoverageView)
def coverage_route(
    principal: Viewer,
    engine: EngineDependency,
    dimension: Dimension = "recorded_year",
    recorded_year: Annotated[int | None, Query(ge=1900, le=2200)] = None,
    department_id: UUID | None = None,
    research_type: str | None = None,
    semester: Annotated[str | None, Query(max_length=36)] = None,
    workflow_status: str | None = None,
    research_area: str | None = None,
    technology: str | None = None,
    publication_status: str | None = None,
) -> CoverageView:
    filters = _requested_filters(
        recorded_year=recorded_year,
        department_id=department_id,
        research_type=research_type,
        semester=semester,
        workflow_status=workflow_status,
        research_area=research_area,
        technology=technology,
        publication_status=publication_status,
    )
    with coverage_read(engine) as connection:
        return _coverage_view(
            coverage(
                connection,
                principal,
                dimension=dimension,
                filters=filters,
                now=utc_now(),
            )
        )


@router.get("/analytics/coverage/drill-down", response_model=DrillDownView)
def coverage_drill_down_route(
    principal: Viewer,
    engine: EngineDependency,
    dimension: Dimension,
    bucket: Annotated[str, Query(min_length=1, max_length=100)],
    recorded_year: Annotated[int | None, Query(ge=1900, le=2200)] = None,
    department_id: UUID | None = None,
    research_type: str | None = None,
    semester: Annotated[str | None, Query(max_length=36)] = None,
    workflow_status: str | None = None,
    research_area: str | None = None,
    technology: str | None = None,
    publication_status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> DrillDownView:
    filters = _requested_filters(
        recorded_year=recorded_year,
        department_id=department_id,
        research_type=research_type,
        semester=semester,
        workflow_status=workflow_status,
        research_area=research_area,
        technology=technology,
        publication_status=publication_status,
    )
    with coverage_read(engine) as connection:
        return _drill_view(
            drill_down(
                connection,
                principal,
                dimension=dimension,
                bucket_key=bucket,
                filters=filters,
                limit=limit,
                offset=offset,
                now=utc_now(),
            )
        )


__all__ = ["router"]
