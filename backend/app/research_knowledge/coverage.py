"""Authorization-first PostgreSQL coverage analytics for RM-060."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import Connection, select

from app.identity.public import Capability, Principal
from app.organization.public import get_department, semesters_by_id
from app.research_knowledge.tables import (
    research_areas,
    research_work_areas,
    research_work_technologies,
    technologies,
)
from app.research_lifecycle.public import visible_work_coverage_query

Dimension = Literal[
    "recorded_year",
    "semester",
    "department",
    "research_type",
    "workflow_status",
    "research_area",
    "technology",
    "publication_status",
]
Suppression = Literal["VISIBLE", "PRIMARY", "SECONDARY"]

DIMENSIONS: tuple[Dimension, ...] = (
    "recorded_year",
    "semester",
    "department",
    "research_type",
    "workflow_status",
    "research_area",
    "technology",
    "publication_status",
)
MINIMUM_GROUP_SIZE = 5
SUPPRESSION_POLICY = "coverage-suppression-v1"
METRIC_ID = "research_work_count_v1"
UNCLASSIFIED = "UNCLASSIFIED"
# RM-105: works approved before semesters existed, and imported works.
NO_SEMESTER = "none"
INTERNAL_ONLY = "INTERNAL_ONLY"
RESEARCH_TYPE_LABELS = {
    "BSC_PROJECT": "BSc project",
    "MASTERS_THESIS": "Master's thesis",
    "FACULTY_RESEARCH": "Faculty research",
}
STATUS_LABELS = {"active": "Active", "completed": "Completed", "archived": "Archived"}
GOVERNANCE_CAPABILITIES = frozenset(
    {
        Capability.WORKSPACE_DEPARTMENT,
        Capability.WORKSPACE_FACULTY,
        Capability.WORKSPACE_RESEARCH_ADMINISTRATION,
    }
)


class CoverageRuleError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class Classification:
    id: UUID
    code: str
    name: str


@dataclass(frozen=True, slots=True)
class WorkRecord:
    research_work_id: UUID
    title: str
    research_type: str
    status: str
    department_id: UUID
    department_name: str
    created_at: datetime
    semester_id: UUID | None = None
    semester_name: str = "No semester"

    @property
    def recorded_year(self) -> int:
        return self.created_at.year

    @property
    def semester_key(self) -> str:
        return NO_SEMESTER if self.semester_id is None else str(self.semester_id)


@dataclass(frozen=True, slots=True)
class CoverageFilters:
    recorded_year: int | None = None
    # A semester id, or "none" (RM-105).
    semester: str | None = None
    department_id: UUID | None = None
    research_type: str | None = None
    workflow_status: str | None = None
    research_area: str | None = None
    technology: str | None = None
    publication_status: str | None = None


@dataclass(frozen=True, slots=True)
class CoverageBucket:
    key: str
    label: str
    count: int | None
    suppression: Suppression

    @property
    def drill_down_available(self) -> bool:
        return self.suppression == "VISIBLE" and self.count is not None and self.count > 0


@dataclass(frozen=True, slots=True)
class FilterOption:
    key: str
    label: str


@dataclass(frozen=True, slots=True)
class CoverageResult:
    dimension: Dimension
    filters: CoverageFilters
    population_total: int | None
    buckets: tuple[CoverageBucket, ...]
    filter_options: dict[Dimension, tuple[FilterOption, ...]]
    as_of: datetime


@dataclass(frozen=True, slots=True)
class DrillDownItem:
    research_work_id: UUID
    title: str
    research_type: str
    status: str
    department_id: UUID
    department_name: str
    recorded_year: int


@dataclass(frozen=True, slots=True)
class DrillDownResult:
    dimension: Dimension
    bucket: CoverageBucket
    filters: CoverageFilters
    total: int
    items: tuple[DrillDownItem, ...]
    limit: int
    offset: int
    as_of: datetime


@dataclass(frozen=True, slots=True)
class _PreparedPopulation:
    filtered: tuple[WorkRecord, ...]
    areas: dict[UUID, tuple[Classification, ...]]
    technologies: dict[UUID, tuple[Classification, ...]]


def _require_governance(principal: Principal) -> None:
    if not any(principal.can(capability) for capability in GOVERNANCE_CAPABILITIES):
        raise CoverageRuleError(
            403,
            "coverage_role_required",
            "Coverage is available only to an authorized governance role.",
        )


def _authorized_records(connection: Connection, principal: Principal) -> tuple[WorkRecord, ...]:
    rows = connection.execute(
        visible_work_coverage_query(principal).order_by("created_at", "research_work_id")
    ).mappings()
    rows = list(rows)
    semesters = semesters_by_id(connection, [row["semester_id"] for row in rows])
    records: list[WorkRecord] = []
    departments: dict[UUID, str] = {}
    for row in rows:
        department_id: UUID = row["department_id"]
        if department_id not in departments:
            department = get_department(connection, department_id)
            if department is None:
                continue
            departments[department_id] = department.name
        records.append(
            WorkRecord(
                research_work_id=row["research_work_id"],
                title=row["title"],
                research_type=row["research_type"],
                status=row["work_status"],
                department_id=department_id,
                department_name=departments[department_id],
                created_at=row["created_at"],
                semester_id=row["semester_id"],
                semester_name=(
                    semesters[row["semester_id"]].name
                    if row["semester_id"] in semesters
                    else "No semester"
                ),
            )
        )
    return tuple(records)


def _classifications(
    connection: Connection,
    work_ids: tuple[UUID, ...],
    *,
    association: Literal["area", "technology"],
) -> dict[UUID, tuple[Classification, ...]]:
    if not work_ids:
        return {}
    if association == "area":
        link, taxonomy, foreign_key = research_work_areas, research_areas, "research_area_id"
    else:
        link, taxonomy, foreign_key = (
            research_work_technologies,
            technologies,
            "technology_id",
        )
    rows = connection.execute(
        select(
            link.c.research_work_id,
            taxonomy.c.id,
            taxonomy.c.code,
            taxonomy.c.name,
        )
        .join(taxonomy, taxonomy.c.id == link.c[foreign_key])
        .where(
            link.c.research_work_id.in_(work_ids),
            link.c.validation_state == "VERIFIED",
            # RM-095 D1: deactivation stops new selection only; history keeps its terms.
        )
        .order_by(link.c.research_work_id, taxonomy.c.name, taxonomy.c.id)
    )
    grouped: dict[UUID, list[Classification]] = {}
    for work_id, classification_id, code, name in rows:
        grouped.setdefault(work_id, []).append(Classification(classification_id, code, name))
    return {work_id: tuple(values) for work_id, values in grouped.items()}


def _classification_matches(values: tuple[Classification, ...], requested: str | None) -> bool:
    if requested is None:
        return True
    if requested == UNCLASSIFIED:
        return not values
    return any(str(value.id) == requested for value in values)


def _apply_filters(
    records: tuple[WorkRecord, ...],
    filters: CoverageFilters,
    areas: dict[UUID, tuple[Classification, ...]],
    technology_values: dict[UUID, tuple[Classification, ...]],
) -> tuple[WorkRecord, ...]:
    return tuple(
        record
        for record in records
        if (filters.recorded_year is None or record.recorded_year == filters.recorded_year)
        and (filters.semester is None or record.semester_key == filters.semester)
        and (filters.department_id is None or record.department_id == filters.department_id)
        and (filters.research_type is None or record.research_type == filters.research_type)
        and (filters.workflow_status is None or record.status == filters.workflow_status)
        and _classification_matches(areas.get(record.research_work_id, ()), filters.research_area)
        and _classification_matches(
            technology_values.get(record.research_work_id, ()), filters.technology
        )
        and (filters.publication_status is None or filters.publication_status == INTERNAL_ONLY)
    )


def _values(
    record: WorkRecord,
    dimension: Dimension,
    areas: dict[UUID, tuple[Classification, ...]],
    technology_values: dict[UUID, tuple[Classification, ...]],
) -> tuple[tuple[str, str], ...]:
    if dimension == "recorded_year":
        value = str(record.recorded_year)
        return ((value, value),)
    if dimension == "semester":
        return ((record.semester_key, record.semester_name),)
    if dimension == "department":
        return ((str(record.department_id), record.department_name),)
    if dimension == "research_type":
        return ((record.research_type, RESEARCH_TYPE_LABELS[record.research_type]),)
    if dimension == "workflow_status":
        return ((record.status, STATUS_LABELS[record.status]),)
    if dimension == "publication_status":
        return ((INTERNAL_ONLY, "Internal only"),)
    classifications = (
        areas.get(record.research_work_id, ())
        if dimension == "research_area"
        else technology_values.get(record.research_work_id, ())
    )
    if not classifications:
        return ((UNCLASSIFIED, "Unclassified"),)
    return tuple((str(value.id), value.name) for value in classifications)


def _raw_buckets(
    records: tuple[WorkRecord, ...],
    dimension: Dimension,
    areas: dict[UUID, tuple[Classification, ...]],
    technology_values: dict[UUID, tuple[Classification, ...]],
) -> list[tuple[str, str, int]]:
    grouped: dict[str, tuple[str, set[UUID]]] = {}
    for record in records:
        for key, label in _values(record, dimension, areas, technology_values):
            current = grouped.setdefault(key, (label, set()))
            current[1].add(record.research_work_id)
    buckets = [(key, label, len(work_ids)) for key, (label, work_ids) in grouped.items()]
    if dimension == "recorded_year":
        return sorted(buckets, key=lambda item: int(item[0]))
    return sorted(buckets, key=lambda item: (item[1].casefold(), item[0]))


def _suppress(raw: list[tuple[str, str, int]]) -> tuple[CoverageBucket, ...]:
    primary = {key for key, _label, count in raw if 0 < count < MINIMUM_GROUP_SIZE}
    secondary: str | None = None
    if primary:
        candidates = [item for item in raw if item[2] >= MINIMUM_GROUP_SIZE]
        if candidates:
            secondary = min(candidates, key=lambda item: (item[2], item[1].casefold(), item[0]))[0]
    buckets: list[CoverageBucket] = []
    for key, label, count in raw:
        suppression: Suppression = "VISIBLE"
        if key in primary:
            suppression = "PRIMARY"
        elif key == secondary:
            suppression = "SECONDARY"
        buckets.append(
            CoverageBucket(
                key=key,
                label=label,
                count=count if suppression == "VISIBLE" else None,
                suppression=suppression,
            )
        )
    return tuple(buckets)


def _options(
    records: tuple[WorkRecord, ...],
    areas: dict[UUID, tuple[Classification, ...]],
    technology_values: dict[UUID, tuple[Classification, ...]],
) -> dict[Dimension, tuple[FilterOption, ...]]:
    return {
        dimension: tuple(
            FilterOption(bucket.key, bucket.label)
            for bucket in _suppress(_raw_buckets(records, dimension, areas, technology_values))
            if bucket.suppression == "VISIBLE"
        )
        for dimension in DIMENSIONS
    }


def _prepare_population(
    connection: Connection,
    principal: Principal,
    filters: CoverageFilters,
) -> _PreparedPopulation:
    _require_governance(principal)
    authorized = _authorized_records(connection, principal)
    work_ids = tuple(record.research_work_id for record in authorized)
    areas = _classifications(connection, work_ids, association="area")
    technologies = _classifications(connection, work_ids, association="technology")
    return _PreparedPopulation(
        filtered=_apply_filters(authorized, filters, areas, technologies),
        areas=areas,
        technologies=technologies,
    )


def _coverage_from_population(
    population: _PreparedPopulation,
    *,
    dimension: Dimension,
    filters: CoverageFilters,
    now: datetime,
) -> CoverageResult:
    buckets = _suppress(
        _raw_buckets(
            population.filtered,
            dimension,
            population.areas,
            population.technologies,
        )
    )
    suppressed = any(bucket.suppression != "VISIBLE" for bucket in buckets)
    return CoverageResult(
        dimension=dimension,
        filters=filters,
        population_total=None if suppressed else len(population.filtered),
        buckets=buckets,
        filter_options=_options(
            population.filtered,
            population.areas,
            population.technologies,
        ),
        as_of=now,
    )


def coverage(
    connection: Connection,
    principal: Principal,
    *,
    dimension: Dimension,
    filters: CoverageFilters,
    now: datetime,
) -> CoverageResult:
    population = _prepare_population(connection, principal, filters)
    return _coverage_from_population(
        population,
        dimension=dimension,
        filters=filters,
        now=now,
    )


def drill_down(
    connection: Connection,
    principal: Principal,
    *,
    dimension: Dimension,
    bucket_key: str,
    filters: CoverageFilters,
    limit: int,
    offset: int,
    now: datetime,
) -> DrillDownResult:
    population = _prepare_population(connection, principal, filters)
    result = _coverage_from_population(
        population,
        dimension=dimension,
        filters=filters,
        now=now,
    )
    bucket = next((item for item in result.buckets if item.key == bucket_key), None)
    if bucket is None:
        raise CoverageRuleError(404, "coverage_slice_not_found", "Coverage slice not found.")
    if not bucket.drill_down_available:
        raise CoverageRuleError(
            403,
            "coverage_slice_suppressed",
            "This coverage slice is too small to display.",
        )
    matching = [
        record
        for record in population.filtered
        if any(
            key == bucket_key
            for key, _label in _values(
                record,
                dimension,
                population.areas,
                population.technologies,
            )
        )
    ]
    matching.sort(
        key=lambda record: (
            -int(record.created_at.timestamp()),
            record.title.casefold(),
            str(record.research_work_id),
        )
    )
    return DrillDownResult(
        dimension=dimension,
        bucket=bucket,
        filters=filters,
        total=len(matching),
        items=tuple(
            DrillDownItem(
                research_work_id=record.research_work_id,
                title=record.title,
                research_type=record.research_type,
                status=record.status,
                department_id=record.department_id,
                department_name=record.department_name,
                recorded_year=record.recorded_year,
            )
            for record in matching[offset : offset + limit]
        ),
        limit=limit,
        offset=offset,
        as_of=now,
    )


__all__ = [
    "DIMENSIONS",
    "INTERNAL_ONLY",
    "METRIC_ID",
    "MINIMUM_GROUP_SIZE",
    "SUPPRESSION_POLICY",
    "CoverageFilters",
    "CoverageResult",
    "CoverageRuleError",
    "Dimension",
    "DrillDownResult",
    "coverage",
    "drill_down",
]
