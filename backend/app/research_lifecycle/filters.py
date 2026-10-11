"""Research type and semester filters shared by every staff list (RM-105)."""

from typing import Literal
from uuid import UUID

from sqlalchemy import ColumnElement

from app.system.problems import ApplicationProblem

# A semester's id, or "none" for records made before semesters existed.
SemesterFilter = UUID | Literal["none"] | None
RESEARCH_TYPES = frozenset({"BSC_PROJECT", "MASTERS_THESIS", "FACULTY_RESEARCH"})


def parse_semester(value: str | None) -> SemesterFilter:
    """The ``semester`` query parameter: a semester id, ``none``, or absent for all."""
    if value is None or value == "":
        return None
    if value == "none":
        return "none"
    try:
        return UUID(value)
    except ValueError as error:
        raise ApplicationProblem(
            422,
            "validation_failed",
            "Choose a semester, or none.",
            {"field_errors": [{"field": "query.semester", "message": "Not a semester."}]},
        ) from error


def parse_research_type(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    if value not in RESEARCH_TYPES:
        raise ApplicationProblem(
            422,
            "validation_failed",
            "Choose a research type.",
            {"field_errors": [{"field": "query.research_type", "message": "Not a research type."}]},
        )
    return value


def filter_conditions(
    research_type_column: ColumnElement[str],
    semester_column: ColumnElement[UUID | None],
    *,
    research_type: str | None,
    semester: SemesterFilter,
) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if research_type is not None:
        conditions.append(research_type_column == research_type)
    if semester == "none":
        conditions.append(semester_column.is_(None))
    elif semester is not None:
        conditions.append(semester_column == semester)
    return conditions
