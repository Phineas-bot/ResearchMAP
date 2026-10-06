from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Connection, Engine

from app.governance_audit.public import record_audit
from app.identity.public import (
    Capability,
    Principal,
    database_engine,
    require_capability,
    require_principal,
    utc_now,
)
from app.organization.public import (
    DuplicateOrganizationCode,
    OrganizationRuleError,
    create_academic_period,
    create_department,
    create_faculty,
    get_faculty,
    list_academic_periods,
    list_departments,
    list_faculties,
    update_academic_period,
    update_department,
    update_faculty,
)
from app.system.problems import ApplicationProblem

router = APIRouter()

EngineDependency = Annotated[Engine, Depends(database_engine)]
Member = Annotated[Principal, Depends(require_principal)]
# RM-095: the Research Administrator maintains the organization; system administration
# manages accounts only.
Administrator = Annotated[
    Principal, Depends(require_capability(Capability.WORKSPACE_RESEARCH_ADMINISTRATION))
]
Page = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]
_CODE = r"^[A-Z0-9][A-Z0-9_-]{0,19}$"


class FacultyView(BaseModel):
    id: UUID
    code: str
    name: str
    status: str


class DepartmentView(FacultyView):
    faculty_id: UUID


class AcademicPeriodView(BaseModel):
    id: UUID
    code: str
    name: str
    starts_on: date
    ends_on: date
    status: str


class FacultyPage(BaseModel):
    items: list[FacultyView]
    page: int
    page_size: int
    total: int


class DepartmentPage(BaseModel):
    items: list[DepartmentView]
    page: int
    page_size: int
    total: int


class AcademicPeriodPage(BaseModel):
    items: list[AcademicPeriodView]
    page: int
    page_size: int
    total: int


class CreateFacultyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(pattern=_CODE)
    name: str = Field(min_length=1, max_length=200)


class CreateDepartmentRequest(CreateFacultyRequest):
    faculty_id: UUID


class CreateAcademicPeriodRequest(CreateFacultyRequest):
    starts_on: date
    ends_on: date

    @model_validator(mode="after")
    def _ordered(self) -> "CreateAcademicPeriodRequest":
        if self.ends_on <= self.starts_on:
            raise ValueError("ends_on must be after starts_on")
        return self


class UpdateUnitRequest(BaseModel):
    """RM-095: rename or (de)activate; codes never change."""

    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    status: Literal["active", "inactive"] | None = None


def _duplicate() -> ApplicationProblem:
    return ApplicationProblem(409, "code_in_use", "The code is already in use.")


@router.get("/faculties", response_model=FacultyPage)
def faculties_route(
    _member: Member, engine: EngineDependency, page: Page = 1, page_size: PageSize = 50
) -> FacultyPage:
    with engine.connect() as connection:
        items, total = list_faculties(connection, offset=(page - 1) * page_size, limit=page_size)
    return FacultyPage(
        items=[FacultyView(id=f.id, code=f.code, name=f.name, status=f.status) for f in items],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/departments", response_model=DepartmentPage)
def departments_route(
    _member: Member,
    engine: EngineDependency,
    faculty_id: UUID | None = None,
    page: Page = 1,
    page_size: PageSize = 50,
) -> DepartmentPage:
    with engine.connect() as connection:
        items, total = list_departments(
            connection, faculty_id=faculty_id, offset=(page - 1) * page_size, limit=page_size
        )
    return DepartmentPage(
        items=[
            DepartmentView(
                id=d.id, faculty_id=d.faculty_id, code=d.code, name=d.name, status=d.status
            )
            for d in items
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/academic-periods", response_model=AcademicPeriodPage)
def academic_periods_route(
    _member: Member, engine: EngineDependency, page: Page = 1, page_size: PageSize = 50
) -> AcademicPeriodPage:
    with engine.connect() as connection:
        items, total = list_academic_periods(
            connection, offset=(page - 1) * page_size, limit=page_size
        )
    return AcademicPeriodPage(
        items=[
            AcademicPeriodView(
                id=p.id,
                code=p.code,
                name=p.name,
                starts_on=p.starts_on,
                ends_on=p.ends_on,
                status=p.status,
            )
            for p in items
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


def _audit_created(
    actor: Principal, connection: Connection, resource_type: str, resource_id: UUID, code: str
) -> None:
    record_audit(
        connection,
        action=f"organization.{resource_type}_created",
        resource_type=resource_type,
        resource_id=resource_id,
        actor_user_id=actor.user_id,
        actor_role=None if actor.active_role is None else actor.active_role.role_code,
        occurred_at=utc_now(),
        details={"code": code},
    )


@router.post("/admin/faculties", response_model=FacultyView, status_code=status.HTTP_201_CREATED)
def create_faculty_route(
    body: CreateFacultyRequest, actor: Administrator, engine: EngineDependency
) -> FacultyView:
    try:
        with engine.begin() as connection:
            faculty = create_faculty(connection, code=body.code, name=body.name, now=utc_now())
            _audit_created(actor, connection, "faculty", faculty.id, body.code)
    except DuplicateOrganizationCode as error:
        raise _duplicate() from error
    return FacultyView(id=faculty.id, code=faculty.code, name=faculty.name, status=faculty.status)


@router.post(
    "/admin/departments", response_model=DepartmentView, status_code=status.HTTP_201_CREATED
)
def create_department_route(
    body: CreateDepartmentRequest, actor: Administrator, engine: EngineDependency
) -> DepartmentView:
    try:
        with engine.begin() as connection:
            faculty = get_faculty(connection, body.faculty_id, lock=True)
            if faculty is None or faculty.status != "active":
                raise ApplicationProblem(
                    422, "invalid_faculty", "The faculty does not exist or is inactive."
                )
            department = create_department(
                connection,
                faculty_id=body.faculty_id,
                code=body.code,
                name=body.name,
                now=utc_now(),
            )
            _audit_created(actor, connection, "department", department.id, body.code)
    except DuplicateOrganizationCode as error:
        raise _duplicate() from error
    return DepartmentView(
        id=department.id,
        faculty_id=department.faculty_id,
        code=department.code,
        name=department.name,
        status=department.status,
    )


@router.post(
    "/admin/academic-periods",
    response_model=AcademicPeriodView,
    status_code=status.HTTP_201_CREATED,
)
def create_academic_period_route(
    body: CreateAcademicPeriodRequest, actor: Administrator, engine: EngineDependency
) -> AcademicPeriodView:
    try:
        with engine.begin() as connection:
            period = create_academic_period(
                connection,
                code=body.code,
                name=body.name,
                starts_on=body.starts_on,
                ends_on=body.ends_on,
                now=utc_now(),
            )
            _audit_created(actor, connection, "academic_period", period.id, body.code)
    except DuplicateOrganizationCode as error:
        raise _duplicate() from error
    return AcademicPeriodView(
        id=period.id,
        code=period.code,
        name=period.name,
        starts_on=period.starts_on,
        ends_on=period.ends_on,
        status=period.status,
    )


def _audit_updated(
    actor: Principal,
    connection: Connection,
    resource_type: str,
    resource_id: UUID,
    before: dict[str, Any],
    after: dict[str, Any],
) -> None:
    if not after:
        return
    record_audit(
        connection,
        action=f"organization.{resource_type}_updated",
        resource_type=resource_type,
        resource_id=resource_id,
        actor_user_id=actor.user_id,
        actor_role=None if actor.active_role is None else actor.active_role.role_code,
        occurred_at=utc_now(),
        details={"before": before, "after": after},
    )


def _not_found() -> ApplicationProblem:
    return ApplicationProblem(404, "not_found", "Resource not found.")


def _rule(error: OrganizationRuleError) -> ApplicationProblem:
    return ApplicationProblem(409, error.code, error.message)


@router.patch("/admin/faculties/{faculty_id}", response_model=FacultyView)
def update_faculty_route(
    faculty_id: UUID, body: UpdateUnitRequest, actor: Administrator, engine: EngineDependency
) -> FacultyView:
    try:
        with engine.begin() as connection:
            result = update_faculty(connection, faculty_id, name=body.name, status=body.status)
            if result is None:
                raise _not_found()
            faculty, before, after = result
            _audit_updated(actor, connection, "faculty", faculty_id, before, after)
    except OrganizationRuleError as error:
        raise _rule(error) from error
    return FacultyView(id=faculty.id, code=faculty.code, name=faculty.name, status=faculty.status)


@router.patch("/admin/departments/{department_id}", response_model=DepartmentView)
def update_department_route(
    department_id: UUID, body: UpdateUnitRequest, actor: Administrator, engine: EngineDependency
) -> DepartmentView:
    try:
        with engine.begin() as connection:
            result = update_department(
                connection, department_id, name=body.name, status=body.status
            )
            if result is None:
                raise _not_found()
            department, before, after = result
            _audit_updated(actor, connection, "department", department_id, before, after)
    except OrganizationRuleError as error:
        raise _rule(error) from error
    return DepartmentView(
        id=department.id,
        faculty_id=department.faculty_id,
        code=department.code,
        name=department.name,
        status=department.status,
    )


@router.patch("/admin/academic-periods/{period_id}", response_model=AcademicPeriodView)
def update_academic_period_route(
    period_id: UUID, body: UpdateUnitRequest, actor: Administrator, engine: EngineDependency
) -> AcademicPeriodView:
    with engine.begin() as connection:
        result = update_academic_period(connection, period_id, name=body.name, status=body.status)
        if result is None:
            raise _not_found()
        period, before, after = result
        _audit_updated(actor, connection, "academic_period", period_id, before, after)
    return AcademicPeriodView(
        id=period.id,
        code=period.code,
        name=period.name,
        starts_on=period.starts_on,
        ends_on=period.ends_on,
        status=period.status,
    )
