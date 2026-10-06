"""Public interface of the organization module for other modules."""

from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import Connection, Executable, RowMapping, Select, func, select, update
from sqlalchemy.exc import IntegrityError

from app.organization.tables import academic_periods, departments, faculties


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
