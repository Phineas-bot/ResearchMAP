"""Role-aware lists and counts of ResearchWorks (RM-025).

Each view is one query with authorization in its WHERE clause, and a view's list and its
count run that same query, so they always agree. The conditions mirror ``access`` and
the workflow authority in ``workflow_service``: "Waiting for you" holds exactly the works
where the viewer has an available action now. Views are chosen by the active role; a
role without research works has none.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import ColumnElement, Connection, Select, and_, exists, false, func, or_, select

from app.identity.public import Capability, Principal, display_names, role_holders
from app.organization.public import faculty_departments
from app.research_lifecycle.filters import SemesterFilter, filter_conditions
from app.research_lifecycle.tables import (
    research_participants,
    research_works,
    work_assignments,
    workflow_instances,
    workflow_stages,
)
from app.research_lifecycle.team import ROLE_CODES, holds_role
from app.research_lifecycle.workflows import ASSIGNED_ROLES

ViewKey = Literal[
    "mine",
    "assigned",
    "department",
    "faculty",
    "waiting",
    "unassigned",
    "ready_to_archive",
    "archival",
]


@dataclass(frozen=True, slots=True)
class View:
    key: ViewKey
    label: str


VIEWS: dict[Capability, tuple[View, ...]] = {
    Capability.WORKSPACE_RESEARCH: (
        View("mine", "Your research works"),
        View("waiting", "Waiting for you"),
    ),
    Capability.WORKSPACE_SUPERVISION: (
        View("assigned", "Assigned to you"),
        View("waiting", "Waiting for you"),
    ),
    Capability.WORKSPACE_REVIEW: (
        View("assigned", "Assigned to you"),
        View("waiting", "Waiting for you"),
    ),
    Capability.WORKSPACE_DEPARTMENT: (
        View("department", "Department research works"),
        View("waiting", "Waiting for you"),
        View("unassigned", "Missing a supervisor or examiner"),
    ),
    Capability.WORKSPACE_FACULTY: (
        View("faculty", "Faculty research works"),
        View("waiting", "Waiting for you"),
    ),
    Capability.WORKSPACE_RESEARCH_ADMINISTRATION: (
        View("ready_to_archive", "Ready to archive"),
        View("archival", "Completed and archived works"),
    ),
}
# The assigned role each staff capability acts as.
ASSIGNED_AS: dict[Capability, str] = {
    Capability.WORKSPACE_SUPERVISION: "supervisor",
    Capability.WORKSPACE_REVIEW: "examiner",
}


def views_for(principal: Principal) -> tuple[View, ...]:
    """The active role's views, the default first; none for roles without research works."""
    for capability, views in VIEWS.items():
        if principal.can(capability):
            return views
    return ()


@dataclass(frozen=True, slots=True)
class Member:
    user_id: UUID
    display_name: str
    # Whether the assignee still holds the matching role in the department.
    eligible: bool


@dataclass(frozen=True, slots=True)
class PortfolioItem:
    id: UUID
    title: str
    research_type: str
    status: str
    department_id: UUID
    owner_user_id: UUID
    owner_name: str
    stage_code: str
    stage_name: str
    responsible: str | None
    awaiting_assignment: bool
    supervisor: Member | None
    examiner: Member | None
    updated_at: datetime
    semester_id: UUID | None = None


_works = research_works
_instances = workflow_instances
_stage = workflow_stages.alias("current_stage")


def _eligibly_assigned(role: str, now: datetime) -> ColumnElement[bool]:
    """The work has an unended assignment of this role whose holder still has the role."""
    holders = role_holders(ROLE_CODES[role], now=now).subquery()
    return exists(
        select(work_assignments.c.id)
        .join(holders, holders.c.user_id == work_assignments.c.user_id)
        .where(
            work_assignments.c.research_work_id == _works.c.id,
            work_assignments.c.role == role,
            work_assignments.c.ended_at.is_(None),
            holders.c.department_id == _works.c.department_id,
        )
    )


def _needs(role: str, now: datetime) -> ColumnElement[bool]:
    """The work's template has a stage for this role, and no eligible assignee holds it."""
    template_stage = workflow_stages.alias(f"{role}_stage")
    return and_(
        exists(
            select(template_stage.c.id).where(
                template_stage.c.template_id == _instances.c.template_id,
                template_stage.c.responsible == role,
            )
        ),
        ~_eligibly_assigned(role, now),
    )


def _assigned_to(principal: Principal, role: str) -> ColumnElement[bool]:
    return exists(
        select(work_assignments.c.id).where(
            work_assignments.c.research_work_id == _works.c.id,
            work_assignments.c.user_id == principal.user_id,
            work_assignments.c.role == role,
            work_assignments.c.ended_at.is_(None),
        )
    )


def _co_researcher(principal: Principal) -> ColumnElement[bool]:
    return exists(
        select(research_participants.c.id).where(
            research_participants.c.research_work_id == _works.c.id,
            research_participants.c.user_id == principal.user_id,
            research_participants.c.contribution_role == "co_researcher",
            research_participants.c.ended_at.is_(None),
        )
    )


def condition(principal: Principal, key: ViewKey, *, now: datetime) -> ColumnElement[bool]:
    """The authorized filter for one of the principal's views."""
    role = principal.active_role
    if role is None or key not in {view.key for view in views_for(principal)}:
        return false()
    me = principal.user_id
    in_department = _works.c.department_id == role.scope.department_id
    not_own = _works.c.owner_user_id != me
    responsible = _stage.c.responsible

    if principal.can(Capability.WORKSPACE_RESEARCH):
        if key == "mine":
            return and_(in_department, or_(_works.c.owner_user_id == me, _co_researcher(principal)))
        return and_(in_department, _works.c.owner_user_id == me, responsible == "owner")
    # A supervisor acts as supervisor and as examiner (RM-100), possibly on the same work.
    positions = [
        assigned for capability, assigned in ASSIGNED_AS.items() if principal.can(capability)
    ]
    if positions:
        if key == "assigned":
            return and_(
                in_department, or_(*(_assigned_to(principal, position) for position in positions))
            )
        return and_(
            in_department,
            not_own,
            or_(
                *(
                    and_(_assigned_to(principal, position), responsible == position)
                    for position in positions
                )
            ),
        )
    if principal.can(Capability.WORKSPACE_DEPARTMENT):
        if key == "department":
            return in_department
        if key == "waiting":
            return and_(in_department, responsible == "department_coordinator", not_own)
        return and_(
            in_department,
            _works.c.status == "active",
            or_(_needs("supervisor", now), _needs("examiner", now)),
        )
    if principal.can(Capability.WORKSPACE_FACULTY) and role.scope.faculty_id is not None:
        in_faculty = _works.c.department_id.in_(faculty_departments(role.scope.faculty_id))
        if key == "faculty":
            return in_faculty
        return and_(in_faculty, responsible == "faculty_administrator", not_own)
    if principal.can(Capability.WORKSPACE_RESEARCH_ADMINISTRATION):
        if key == "ready_to_archive":
            return and_(
                _works.c.status == "completed", responsible == "research_administrator", not_own
            )
        return _works.c.status.in_(("completed", "archived"))
    return false()


def _base(
    principal: Principal,
    key: ViewKey,
    now: datetime,
    *,
    research_type: str | None = None,
    semester: SemesterFilter = None,
) -> Select[Any]:
    filters = filter_conditions(
        _works.c.research_type, _works.c.semester_id, research_type=research_type, semester=semester
    )
    return (
        select(
            _works,
            _instances.c.updated_at.label("workflow_updated_at"),
            _stage.c.code.label("stage_code"),
            _stage.c.name.label("stage_name"),
            _stage.c.responsible.label("stage_responsible"),
        )
        .select_from(
            _works.join(_instances, _instances.c.research_work_id == _works.c.id).join(
                _stage, _stage.c.id == _instances.c.current_stage_id
            )
        )
        .where(condition(principal, key, now=now), *filters)
    )


def count_view(
    connection: Connection,
    principal: Principal,
    key: ViewKey,
    *,
    now: datetime,
    research_type: str | None = None,
    semester: SemesterFilter = None,
) -> int:
    listed = _base(principal, key, now, research_type=research_type, semester=semester).subquery()
    return connection.execute(select(func.count()).select_from(listed)).scalar_one()


def count_by_research_type(
    connection: Connection,
    principal: Principal,
    key: ViewKey,
    *,
    now: datetime,
    semester: SemesterFilter = None,
) -> dict[str, int]:
    """RM-105: a view's count for each research type, with the same query as its list."""
    listed = _base(principal, key, now, semester=semester).subquery()
    rows = connection.execute(
        select(listed.c.research_type, func.count()).group_by(listed.c.research_type)
    )
    counts: dict[str, int] = dict.fromkeys(("BSC_PROJECT", "MASTERS_THESIS", "FACULTY_RESEARCH"), 0)
    counts.update({row[0]: row[1] for row in rows})
    return counts


def list_view(
    connection: Connection,
    principal: Principal,
    key: ViewKey,
    *,
    page: int,
    page_size: int,
    now: datetime,
    research_type: str | None = None,
    semester: SemesterFilter = None,
) -> tuple[list[PortfolioItem], int]:
    """One page of a view, most recently moved first, and the view's total."""
    total = count_view(
        connection, principal, key, now=now, research_type=research_type, semester=semester
    )
    rows = (
        connection.execute(
            _base(principal, key, now, research_type=research_type, semester=semester)
            .order_by(_instances.c.updated_at.desc(), _works.c.id)
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        .mappings()
        .all()
    )
    work_ids = [row["id"] for row in rows]
    active = (
        connection.execute(
            select(work_assignments).where(
                work_assignments.c.research_work_id.in_(work_ids),
                work_assignments.c.ended_at.is_(None),
            )
        )
        .mappings()
        .all()
    )
    names = display_names(
        connection, {row["owner_user_id"] for row in rows} | {row["user_id"] for row in active}
    )
    departments = {row["id"]: row["department_id"] for row in rows}
    members: dict[tuple[UUID, str], Member] = {
        (item["research_work_id"], item["role"]): Member(
            user_id=item["user_id"],
            display_name=names.get(item["user_id"], ""),
            eligible=holds_role(
                connection,
                item["user_id"],
                ROLE_CODES[item["role"]],
                departments[item["research_work_id"]],
                now=now,
            ),
        )
        for item in active
    }
    items: list[PortfolioItem] = []
    for row in rows:
        responsible = row["stage_responsible"]
        held = members.get((row["id"], responsible)) if responsible in ASSIGNED_ROLES else None
        items.append(
            PortfolioItem(
                id=row["id"],
                title=row["title"],
                research_type=row["research_type"],
                status=row["status"],
                department_id=row["department_id"],
                owner_user_id=row["owner_user_id"],
                owner_name=names.get(row["owner_user_id"], ""),
                stage_code=row["stage_code"],
                stage_name=row["stage_name"],
                responsible=responsible,
                awaiting_assignment=responsible in ASSIGNED_ROLES
                and (held is None or not held.eligible),
                supervisor=members.get((row["id"], "supervisor")),
                examiner=members.get((row["id"], "examiner")),
                updated_at=row["workflow_updated_at"],
                semester_id=row["semester_id"],
            )
        )
    return items, total
