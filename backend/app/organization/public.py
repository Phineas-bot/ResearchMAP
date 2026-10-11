"""Public interface of the organization module for other modules."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import Connection, Executable, RowMapping, Select, func, select, update
from sqlalchemy.exc import IntegrityError

from app.organization.tables import academic_periods, departments, faculties, semesters

TERMS = ("FALL", "SPRING", "SUMMER")
TERM_NAMES = {"FALL": "Fall", "SPRING": "Spring", "SUMMER": "Summer"}


@dataclass(frozen=True, slots=True)
class FacultyRef:
    id: UUID
    code: str
    name: str
    status: str


@dataclass(frozen=True, slots=True)
class DepartmentRef:
    id: UUID
    faculty_id: UUID
    code: str
    name: str
    status: str


@dataclass(frozen=True, slots=True)
class AcademicPeriodRef:
    id: UUID
    code: str
    name: str
    starts_on: date
    ends_on: date
    status: str


@dataclass(frozen=True, slots=True)
class SemesterRef:
    """A semester of an academic year (RM-105), such as Fall 2026 in 2026-27."""

    id: UUID
    academic_period_id: UUID
    academic_period_code: str
    term: str
    starts_on: date
    ends_on: date
    status: str
    period_status: str

    @property
    def name(self) -> str:
        return f"{TERM_NAMES[self.term]} {self.starts_on.year}"

    def selectable(self, today: date) -> bool:
        """Researchers may choose it: active, in an active year, and not yet ended."""
        return self.status == "active" and self.period_status == "active" and self.ends_on >= today


class DuplicateOrganizationCode(ValueError):
    """Raised when an organization code is already in use in its namespace."""


class OrganizationRuleError(ValueError):
    """An edit that would leave the organization inconsistent (RM-095)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def get_faculty(
    connection: Connection, faculty_id: UUID, *, lock: bool = False
) -> FacultyRef | None:
    """With `lock`, the faculty is share-locked until the transaction ends.

    Anything that makes a department active under a faculty reads it this way, so it
    waits for, or holds off, a concurrent deactivation of that faculty (RM-095 D3).
    """
    statement = select(faculties).where(faculties.c.id == faculty_id)
    if lock:
        statement = statement.with_for_update(read=True)
    found = connection.execute(statement).mappings().first()
    return None if found is None else _faculty(found)


def get_department(connection: Connection, department_id: UUID) -> DepartmentRef | None:
    found = (
        connection.execute(select(departments).where(departments.c.id == department_id))
        .mappings()
        .first()
    )
    return None if found is None else _department(found)


def faculty_departments(faculty_id: UUID) -> Select[UUID]:
    """The IDs of a faculty's departments, as a query to use inside another query."""
    return select(departments.c.id).where(departments.c.faculty_id == faculty_id)


def find_faculty_id(connection: Connection, code: str) -> UUID | None:
    return connection.execute(
        select(faculties.c.id).where(faculties.c.code == code)
    ).scalar_one_or_none()


def find_department_id(connection: Connection, faculty_id: UUID, code: str) -> UUID | None:
    return connection.execute(
        select(departments.c.id).where(
            departments.c.faculty_id == faculty_id, departments.c.code == code
        )
    ).scalar_one_or_none()


def find_academic_period_id(connection: Connection, code: str) -> UUID | None:
    return connection.execute(
        select(academic_periods.c.id).where(academic_periods.c.code == code)
    ).scalar_one_or_none()


def list_faculties(
    connection: Connection, *, offset: int, limit: int
) -> tuple[list[FacultyRef], int]:
    rows = connection.execute(
        select(faculties).order_by(faculties.c.code).offset(offset).limit(limit)
    ).mappings()
    total = connection.execute(select(func.count()).select_from(faculties)).scalar_one()
    return [_faculty(row) for row in rows], total


def list_departments(
    connection: Connection,
    *,
    faculty_id: UUID | None,
    offset: int,
    limit: int,
) -> tuple[list[DepartmentRef], int]:
    conditions = [] if faculty_id is None else [departments.c.faculty_id == faculty_id]
    rows = connection.execute(
        select(departments)
        .where(*conditions)
        .order_by(departments.c.code, departments.c.id)
        .offset(offset)
        .limit(limit)
    ).mappings()
    total = connection.execute(
        select(func.count()).select_from(departments).where(*conditions)
    ).scalar_one()
    return [_department(row) for row in rows], total


def list_academic_periods(
    connection: Connection, *, offset: int, limit: int
) -> tuple[list[AcademicPeriodRef], int]:
    rows = connection.execute(
        select(academic_periods)
        .order_by(academic_periods.c.starts_on.desc())
        .offset(offset)
        .limit(limit)
    ).mappings()
    total = connection.execute(select(func.count()).select_from(academic_periods)).scalar_one()
    return [_period(row) for row in rows], total


def create_faculty(connection: Connection, *, code: str, name: str, now: datetime) -> FacultyRef:
    faculty = FacultyRef(id=uuid4(), code=code, name=name, status="active")
    _insert(
        connection,
        faculties.insert().values(
            id=faculty.id, code=code, name=name, status=faculty.status, created_at=now
        ),
    )
    return faculty


def create_department(
    connection: Connection, *, faculty_id: UUID, code: str, name: str, now: datetime
) -> DepartmentRef:
    department = DepartmentRef(
        id=uuid4(), faculty_id=faculty_id, code=code, name=name, status="active"
    )
    _insert(
        connection,
        departments.insert().values(
            id=department.id,
            faculty_id=faculty_id,
            code=code,
            name=name,
            status=department.status,
            created_at=now,
        ),
    )
    return department


def create_academic_period(
    connection: Connection,
    *,
    code: str,
    name: str,
    starts_on: date,
    ends_on: date,
    now: datetime,
) -> AcademicPeriodRef:
    period = AcademicPeriodRef(
        id=uuid4(), code=code, name=name, starts_on=starts_on, ends_on=ends_on, status="active"
    )
    _insert(
        connection,
        academic_periods.insert().values(
            id=period.id,
            code=code,
            name=name,
            starts_on=starts_on,
            ends_on=ends_on,
            status=period.status,
            created_at=now,
        ),
    )
    return period


def _changes(current: RowMapping, *, name: str | None, status: str | None) -> dict[str, str]:
    changes: dict[str, str] = {}
    if name is not None and name.strip() != current["name"]:
        changes["name"] = name.strip()
    if status is not None and status != current["status"]:
        changes["status"] = status
    return changes


def update_faculty(
    connection: Connection, faculty_id: UUID, *, name: str | None, status: str | None
) -> tuple[FacultyRef, dict[str, str], dict[str, str]] | None:
    """Rename or (de)activate a faculty; codes never change. None when it doesn't exist.

    A faculty with active departments cannot be deactivated (RM-095 D3).
    """
    current = (
        connection.execute(select(faculties).where(faculties.c.id == faculty_id).with_for_update())
        .mappings()
        .first()
    )
    if current is None:
        return None
    changes = _changes(current, name=name, status=status)
    if changes.get("status") == "inactive":
        active = connection.execute(
            select(func.count())
            .select_from(departments)
            .where(departments.c.faculty_id == faculty_id, departments.c.status == "active")
        ).scalar_one()
        if active:
            raise OrganizationRuleError(
                "faculty_has_active_departments",
                "Deactivate the faculty's departments first.",
            )
    if changes:
        connection.execute(update(faculties).where(faculties.c.id == faculty_id).values(**changes))
    before = {key: current[key] for key in changes}
    found = get_faculty(connection, faculty_id)
    assert found is not None
    return found, before, changes


def update_department(
    connection: Connection, department_id: UUID, *, name: str | None, status: str | None
) -> tuple[DepartmentRef, dict[str, str], dict[str, str]] | None:
    """Rename or (de)activate a department; it can only be active in an active faculty."""
    current = (
        connection.execute(
            select(departments).where(departments.c.id == department_id).with_for_update()
        )
        .mappings()
        .first()
    )
    if current is None:
        return None
    changes = _changes(current, name=name, status=status)
    if changes.get("status") == "active":
        faculty = get_faculty(connection, current["faculty_id"], lock=True)
        if faculty is None or faculty.status != "active":
            raise OrganizationRuleError(
                "faculty_inactive", "Reactivate the department's faculty first."
            )
    if changes:
        connection.execute(
            update(departments).where(departments.c.id == department_id).values(**changes)
        )
    before = {key: current[key] for key in changes}
    found = get_department(connection, department_id)
    assert found is not None
    return found, before, changes


def update_academic_period(
    connection: Connection, period_id: UUID, *, name: str | None, status: str | None
) -> tuple[AcademicPeriodRef, dict[str, str], dict[str, str]] | None:
    current = (
        connection.execute(
            select(academic_periods).where(academic_periods.c.id == period_id).with_for_update()
        )
        .mappings()
        .first()
    )
    if current is None:
        return None
    changes = _changes(current, name=name, status=status)
    if changes:
        connection.execute(
            update(academic_periods).where(academic_periods.c.id == period_id).values(**changes)
        )
    before = {key: current[key] for key in changes}
    row = (
        connection.execute(select(academic_periods).where(academic_periods.c.id == period_id))
        .mappings()
        .one()
    )
    return _period(row), before, changes


def _semester_query() -> Select[tuple[object, ...]]:
    return select(
        semesters,
        academic_periods.c.code.label("period_code"),
        academic_periods.c.status.label("period_status"),
    ).join(academic_periods, academic_periods.c.id == semesters.c.academic_period_id)


def _semester(values: RowMapping) -> SemesterRef:
    return SemesterRef(
        id=values["id"],
        academic_period_id=values["academic_period_id"],
        academic_period_code=values["period_code"],
        term=values["term"],
        starts_on=values["starts_on"],
        ends_on=values["ends_on"],
        status=values["status"],
        period_status=values["period_status"],
    )


def list_semesters(
    connection: Connection, *, academic_period_id: UUID | None = None
) -> list[SemesterRef]:
    """Semesters newest first, optionally of one academic year."""
    statement = _semester_query().order_by(semesters.c.starts_on.desc(), semesters.c.id)
    if academic_period_id is not None:
        statement = statement.where(semesters.c.academic_period_id == academic_period_id)
    return [_semester(row) for row in connection.execute(statement).mappings()]


def get_semester(connection: Connection, semester_id: UUID) -> SemesterRef | None:
    row = (
        connection.execute(_semester_query().where(semesters.c.id == semester_id))
        .mappings()
        .first()
    )
    return None if row is None else _semester(row)


def semesters_by_id(connection: Connection, ids: Iterable[UUID | None]) -> dict[UUID, SemesterRef]:
    wanted = {item for item in ids if item is not None}
    if not wanted:
        return {}
    rows = connection.execute(_semester_query().where(semesters.c.id.in_(wanted))).mappings()
    return {row["id"]: _semester(row) for row in rows}


def semester_containing(connection: Connection, day: date) -> SemesterRef | None:
    """The semester whose dates include ``day``, if any (semesters never overlap)."""
    row = (
        connection.execute(
            _semester_query().where(semesters.c.starts_on <= day, semesters.c.ends_on >= day)
        )
        .mappings()
        .first()
    )
    return None if row is None else _semester(row)


def default_semester(choices: list[SemesterRef], today: date) -> SemesterRef | None:
    """The selectable semester containing today, otherwise the next one to start."""
    selectable = sorted(
        (item for item in choices if item.selectable(today)), key=lambda item: item.starts_on
    )
    current = [item for item in selectable if item.starts_on <= today]
    return current[0] if current else (selectable[0] if selectable else None)


def _check_semester(
    connection: Connection,
    period_id: UUID,
    *,
    starts_on: date,
    ends_on: date,
    exclude: UUID | None = None,
) -> None:
    period = (
        connection.execute(select(academic_periods).where(academic_periods.c.id == period_id))
        .mappings()
        .first()
    )
    if period is None:
        raise OrganizationRuleError(
            "invalid_academic_period", "The academic period does not exist."
        )
    if ends_on <= starts_on:
        raise OrganizationRuleError("invalid_dates", "A semester must end after it starts.")
    if starts_on < period["starts_on"] or ends_on > period["ends_on"]:
        raise OrganizationRuleError(
            "semester_outside_period",
            "A semester must start and end within its academic year.",
        )
    overlapping = connection.execute(
        select(semesters.c.id).where(
            semesters.c.academic_period_id == period_id,
            semesters.c.starts_on <= ends_on,
            semesters.c.ends_on >= starts_on,
            *([] if exclude is None else [semesters.c.id != exclude]),
        )
    ).first()
    if overlapping is not None:
        raise OrganizationRuleError(
            "semester_overlap", "Semesters of an academic year can't overlap."
        )


def create_semester(
    connection: Connection,
    *,
    academic_period_id: UUID,
    term: str,
    starts_on: date,
    ends_on: date,
    now: datetime,
) -> SemesterRef:
    # Serialize changes to one year's semesters, so the overlap check holds.
    connection.execute(
        select(academic_periods.c.id)
        .where(academic_periods.c.id == academic_period_id)
        .with_for_update()
    )
    _check_semester(connection, academic_period_id, starts_on=starts_on, ends_on=ends_on)
    semester_id = uuid4()
    _insert(
        connection,
        semesters.insert().values(
            id=semester_id,
            academic_period_id=academic_period_id,
            term=term,
            starts_on=starts_on,
            ends_on=ends_on,
            status="active",
            created_at=now,
        ),
    )
    found = get_semester(connection, semester_id)
    assert found is not None
    return found


def update_semester(
    connection: Connection,
    semester_id: UUID,
    *,
    starts_on: date | None,
    ends_on: date | None,
    status: str | None,
) -> tuple[SemesterRef, dict[str, str], dict[str, str]] | None:
    current = (
        connection.execute(select(semesters).where(semesters.c.id == semester_id).with_for_update())
        .mappings()
        .first()
    )
    if current is None:
        return None
    connection.execute(
        select(academic_periods.c.id)
        .where(academic_periods.c.id == current["academic_period_id"])
        .with_for_update()
    )
    changes: dict[str, object] = {}
    for key, value in (("starts_on", starts_on), ("ends_on", ends_on), ("status", status)):
        if value is not None and value != current[key]:
            changes[key] = value
    if "starts_on" in changes or "ends_on" in changes:
        _check_semester(
            connection,
            current["academic_period_id"],
            starts_on=starts_on or current["starts_on"],
            ends_on=ends_on or current["ends_on"],
            exclude=semester_id,
        )
    if changes:
        connection.execute(update(semesters).where(semesters.c.id == semester_id).values(**changes))
    before = {key: str(current[key]) for key in changes}
    after = {key: str(value) for key, value in changes.items()}
    found = get_semester(connection, semester_id)
    assert found is not None
    return found, before, after


def _insert(connection: Connection, statement: Executable) -> None:
    try:
        with connection.begin_nested():
            connection.execute(statement)
    except IntegrityError as error:
        raise DuplicateOrganizationCode("organization code already exists") from error


def _faculty(values: RowMapping) -> FacultyRef:
    return FacultyRef(values["id"], values["code"], values["name"], values["status"])


def _department(values: RowMapping) -> DepartmentRef:
    return DepartmentRef(
        values["id"], values["faculty_id"], values["code"], values["name"], values["status"]
    )


def _period(values: RowMapping) -> AcademicPeriodRef:
    return AcademicPeriodRef(
        values["id"],
        values["code"],
        values["name"],
        values["starts_on"],
        values["ends_on"],
        values["status"],
    )
