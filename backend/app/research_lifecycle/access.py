"""Who may see a ResearchWork, decided at query time (RM-024, RM-025).

- The owner, acting in a role with ``workspace.research`` for the work's department.
- Department Coordinators of the work's department.
- Faculty Administrators / Deans of the department's faculty.
- The assigned supervisor or examiner, while acting in that role in the work's
  department. Both conditions are checked on every request, so revoking the role or
  ending the assignment ends access at once.
- Active co-researchers, acting in a role with ``workspace.research`` for the department.
- Research Administrators, once the work is completed or archived.

Everyone else, system administrators included, gets the same answer as for a missing
work. ``portfolio`` builds the same rules into SQL for lists and counts.
"""

from typing import Literal
from uuid import UUID

from app.identity.public import Capability, Principal
from app.research_lifecycle.research_works import ResearchWork
from app.research_lifecycle.team import Team

Audience = Literal[
    "owner",
    "department_coordinator",
    "faculty_administrator",
    "supervisor",
    "examiner",
    "co_researcher",
    "research_administrator",
]
# Research Administrators archive completed work and see nothing earlier.
ARCHIVAL_STATUSES: frozenset[str] = frozenset(("completed", "archived"))
# The capability an assigned role acts through.
ASSIGNED_CAPABILITY: dict[str, Capability] = {
    "supervisor": Capability.WORKSPACE_SUPERVISION,
    "examiner": Capability.WORKSPACE_REVIEW,
}
# Audiences that govern the team and read why a membership ended.
GOVERNANCE: frozenset[str] = frozenset(("department_coordinator", "faculty_administrator"))


def work_audience(
    principal: Principal, work: ResearchWork, faculty_id: UUID, team: Team
) -> Audience | None:
    """How the principal may see the work, or None when it must stay invisible."""
    role = principal.active_role
    if role is None:
        return None
    in_department = role.scope.department_id == work.department_id
    researcher = principal.can(Capability.WORKSPACE_RESEARCH) and in_department
    if researcher and work.owner_user_id == principal.user_id:
        return "owner"
    if principal.can(Capability.WORKSPACE_DEPARTMENT) and in_department:
        return "department_coordinator"
    if principal.can(Capability.WORKSPACE_FACULTY) and role.scope.faculty_id == faculty_id:
        return "faculty_administrator"
    for assigned, capability in ASSIGNED_CAPABILITY.items():
        held = team.active_assignment(assigned)
        if (
            principal.can(capability)
            and in_department
            and held is not None
            and held.user_id == principal.user_id
        ):
            return "supervisor" if assigned == "supervisor" else "examiner"
    participation = team.participation_of(principal.user_id)
    if researcher and participation is not None and participation.contribution_role != "lead":
        return "co_researcher"
    if (
        principal.can(Capability.WORKSPACE_RESEARCH_ADMINISTRATION)
        and work.status in ARCHIVAL_STATUSES
    ):
        return "research_administrator"
    return None
