"""Role capabilities and organizational scope rules.

Capabilities come only from the session's single active role assignment
(least privilege). Scope rules decide whether that assignment covers a
resource's organizational unit. Technical administration never implies academic
authority: ``system_administrator`` has no academic workspace capability.
"""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID


class ScopeLevel(StrEnum):
    INSTITUTION = "institution"
    FACULTY = "faculty"
    DEPARTMENT = "department"


class Capability(StrEnum):
    WORKSPACE_RESEARCH = "workspace.research"
    WORKSPACE_SUPERVISION = "workspace.supervision"
    WORKSPACE_REVIEW = "workspace.review"
    WORKSPACE_DEPARTMENT = "workspace.department"
    WORKSPACE_FACULTY = "workspace.faculty"
    WORKSPACE_RESEARCH_ADMINISTRATION = "workspace.research_administration"
    USERS_READ_SCOPED = "users.read_scoped"
    IDENTITY_ADMINISTRATION = "identity.administration"


@dataclass(frozen=True, slots=True)
class RoleDefinition:
    code: str
    name: str
    scope_level: ScopeLevel
    capabilities: frozenset[Capability]


def _role(code: str, name: str, level: ScopeLevel, *capabilities: Capability) -> RoleDefinition:
    return RoleDefinition(code, name, level, frozenset(capabilities))


ROLE_DEFINITIONS: dict[str, RoleDefinition] = {
    role.code: role
    for role in (
        _role("researcher", "Researcher", ScopeLevel.DEPARTMENT, Capability.WORKSPACE_RESEARCH),
        # Supervisors also examine (RM-100): the former Reviewer / Examiner role is retired,
        # and a work's supervisor and examiner positions are both filled by supervisors.
        _role(
            "supervisor",
            "Supervisor",
            ScopeLevel.DEPARTMENT,
            Capability.WORKSPACE_SUPERVISION,
            Capability.WORKSPACE_REVIEW,
        ),
        _role(
            "department_coordinator",
            "Department Coordinator",
            ScopeLevel.DEPARTMENT,
            Capability.WORKSPACE_DEPARTMENT,
            Capability.USERS_READ_SCOPED,
        ),
        _role(
            "faculty_administrator",
            "Faculty Administrator / Dean",
            ScopeLevel.FACULTY,
            Capability.WORKSPACE_FACULTY,
            Capability.USERS_READ_SCOPED,
        ),
        _role(
            "research_administrator",
            "Research Administrator",
            ScopeLevel.INSTITUTION,
            Capability.WORKSPACE_RESEARCH_ADMINISTRATION,
        ),
        _role(
            "system_administrator",
            "System Administrator",
            ScopeLevel.INSTITUTION,
            Capability.IDENTITY_ADMINISTRATION,
            Capability.USERS_READ_SCOPED,
        ),
    )
}

# Stable preference used to choose the initial active role at sign-in.
ROLE_ORDER = tuple(ROLE_DEFINITIONS)


@dataclass(frozen=True, slots=True)
class ScopeGrant:
    level: ScopeLevel
    faculty_id: UUID | None = None
    department_id: UUID | None = None

    def covers(self, *, faculty_id: UUID | None, department_id: UUID | None) -> bool:
        """Whether this grant reaches a unit identified by its faculty and department."""
        if self.level is ScopeLevel.INSTITUTION:
            return True
        if self.level is ScopeLevel.FACULTY:
            return faculty_id is not None and faculty_id == self.faculty_id
        return department_id is not None and department_id == self.department_id


def scope_matches_role(
    role: RoleDefinition, *, faculty_id: UUID | None, department_id: UUID | None
) -> bool:
    if role.scope_level is ScopeLevel.INSTITUTION:
        return faculty_id is None and department_id is None
    if role.scope_level is ScopeLevel.FACULTY:
        return faculty_id is not None and department_id is None
    return department_id is not None and faculty_id is None
