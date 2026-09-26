"""Translate identity records into API views without exposing internal fields."""

from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy import Connection

from app.identity.schemas import (
    MeResponse,
    OrganizationUnit,
    ProfileVisibility,
    ResearcherProfileView,
    ResearcherType,
    RoleAssignmentView,
    RoleScope,
    UserSummary,
)
from app.identity.service import (
    Principal,
    ResearcherProfile,
    RoleAssignment,
    load_profile,
    valid_assignments,
)
from app.organization.public import get_department, get_faculty


def _faculty_unit(connection: Connection, faculty_id: UUID | None) -> OrganizationUnit | None:
    faculty = None if faculty_id is None else get_faculty(connection, faculty_id)
    return (
        None
        if faculty is None
        else OrganizationUnit(id=faculty.id, code=faculty.code, name=faculty.name)
    )


def _department_unit(connection: Connection, department_id: UUID | None) -> OrganizationUnit | None:
    department = None if department_id is None else get_department(connection, department_id)
    return (
        None
        if department is None
        else OrganizationUnit(id=department.id, code=department.code, name=department.name)
    )


def assignment_view(connection: Connection, assignment: RoleAssignment) -> RoleAssignmentView:
    return RoleAssignmentView(
        assignment_id=assignment.id,
        role_code=assignment.role_code,
        role_name=assignment.role_name,
        scope=RoleScope(
            level=assignment.scope.level.value,
            faculty=_faculty_unit(connection, assignment.scope.faculty_id),
            department=_department_unit(connection, assignment.scope.department_id),
        ),
        starts_at=assignment.starts_at,
        ends_at=assignment.ends_at,
    )


def researcher_profile_view(
    connection: Connection, profile: ResearcherProfile | None
) -> ResearcherProfileView | None:
    if profile is None:
        return None
    department = _department_unit(connection, profile.department_id)
    faculty = _faculty_unit(connection, profile.faculty_id)
    assert department is not None and faculty is not None
    return ResearcherProfileView(
        department=department,
        faculty=faculty,
        researcher_type=cast(ResearcherType, profile.researcher_type),
        institutional_identifier=profile.institutional_identifier,
        orcid=profile.orcid,
        profile_visibility=cast(ProfileVisibility, profile.profile_visibility),
    )


def me_view(connection: Connection, principal: Principal, *, now: datetime) -> MeResponse:
    profile = load_profile(connection, principal.user_id)
    assert profile is not None
    return MeResponse(
        user=UserSummary(
            id=principal.user_id, email=principal.email, display_name=principal.display_name
        ),
        password_change_required=principal.password_change_required,
        active_role=None
        if principal.active_role is None
        else assignment_view(connection, principal.active_role),
        roles=[
            assignment_view(connection, assignment)
            for assignment in valid_assignments(connection, principal.user_id, now=now)
        ],
        capabilities=sorted(capability.value for capability in principal.capabilities),
        researcher_profile=researcher_profile_view(connection, profile.researcher_profile),
        csrf_token=principal.csrf_token,
    )
