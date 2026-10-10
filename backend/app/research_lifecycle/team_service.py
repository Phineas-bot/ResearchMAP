"""Changing a ResearchWork's team (RM-025), as approved on issue #21.

- Only the Department Coordinator of the work's department changes the team, while the
  work is active.
- The supervisor and the examiner both hold the Supervisor role in the work's
  department (RM-100), and a co-researcher the Researcher role.
- Each work has at most one active supervisor and one active examiner. The same person
  may hold both positions (owner decision, 2026-10-08).
- The owner and active co-researchers are never assigned, and an assignee is never added
  as a co-researcher.
- Ending needs a trimmed reason of 10 to 2,000 characters. Replacing ends the old
  assignment and creates the new one in one transaction, with the work row locked, so a
  failed replacement leaves the original intact.
- The lead researcher is system-managed and cannot be ended here.
- Every command carries an idempotency key and the team revision it was based on. An
  exact retry returns the original result; a changed payload under the same key, or a
  stale revision, conflicts. A refused command writes nothing.

The order of checks: a hidden work is ``not_found``; then an idempotent retry or a
reused key; then ``forbidden`` for anyone but the coordinator; then invalid input; then
conflicts with the work's current state.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, func, select

from app.governance_audit.public import record_audit
from app.identity.public import Principal, display_names, role_holders
from app.organization.public import DepartmentRef, get_department
from app.research_lifecycle.access import Audience, work_audience
from app.research_lifecycle.events import (
    ASSIGNED_EVENTS,
    ASSIGNMENT_ENDED,
    PARTICIPANT_ADDED,
    PARTICIPANT_ENDED,
    assignment_changed,
    participant_changed,
)
from app.research_lifecycle.research_works import (
    ResearchWork,
    advance_team_revision,
    get_research_work,
)
from app.research_lifecycle.tables import team_commands
from app.research_lifecycle.team import (
    ROLE_CODES,
    Assignment,
    AssignmentRole,
    Participant,
    Team,
    end_assignment_row,
    end_participant_row,
    holds_role,
    insert_assignment,
    insert_participant,
    load_team,
)
from app.system.observability import current_correlation_id
from app.system.work import append_outbox_event

REASON_MIN = 10
REASON_MAX = 2000
CandidateFor = Literal["supervisor", "examiner", "co_researcher"]
ROLE_NAMES: dict[str, str] = {
    "supervisor": "Supervisor",
    "examiner": "Supervisor",
    "co_researcher": "Researcher",
}


class TeamRuleError(Exception):
    def __init__(
        self,
        kind: Literal["not_found", "forbidden", "conflict", "invalid"],
        code: str,
        message: str,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.code = code
        self.message = message
        self.details = dict(details or {})


def _not_found() -> TeamRuleError:
    return TeamRuleError("not_found", "not_found", "Resource not found.")


def _conflict(code: str, message: str, **details: Any) -> TeamRuleError:
    return TeamRuleError("conflict", code, message, details=details)


@dataclass(frozen=True, slots=True)
class TeamContext:
    work: ResearchWork
    department: DepartmentRef
    audience: Audience
    team: Team


@dataclass(frozen=True, slots=True)
class TeamChange:
    """The outcome of one command: the team revision it produced and the record it made."""

    team_revision: int
    result_id: UUID
    replaced_id: UUID | None
    created: bool


def team_context(
    connection: Connection,
    principal: Principal,
    research_work_id: UUID,
    *,
    now: datetime,
    lock: bool = False,
) -> TeamContext:
    """The work and its team as this viewer may see them; ``lock`` holds the work row."""
    work = get_research_work(connection, research_work_id, lock=lock)
    if work is None:
        raise _not_found()
    department = get_department(connection, work.department_id)
    assert department is not None
    team = load_team(connection, work.id, work.department_id, now=now)
    audience = work_audience(principal, work, department.faculty_id, team)
    if audience is None:
        raise _not_found()
    return TeamContext(work=work, department=department, audience=audience, team=team)


def normalize_reason(value: str | None) -> str | None:
    """Unify line endings and trim; an empty reason is no reason."""
    if value is None:
        return None
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    return text or None


def _reason_problems(reason: str | None) -> list[dict[str, str]]:
    if reason is None or len(reason) < REASON_MIN:
        return [
            {"field": "reason", "message": f"Give a reason of at least {REASON_MIN} characters."}
        ]
    if len(reason) > REASON_MAX:
        return [
            {
                "field": "reason",
                "message": f"Keep the reason to {REASON_MAX:,} characters or fewer.",
            }
        ]
    return []


def _invalid(problems: list[dict[str, str]]) -> None:
    if problems:
        raise TeamRuleError(
            "invalid",
            "team_change_invalid",
            "Check the details before changing the team.",
            details={"field_errors": problems},
        )


def _govern(context: TeamContext) -> None:
    if context.audience != "department_coordinator":
        raise TeamRuleError(
            "forbidden",
            "team_change_not_permitted",
            "Only the department coordinator can change this work's team.",
        )


def _current(context: TeamContext, team_revision: int) -> None:
    if context.work.status != "active":
        raise _conflict(
            "research_work_closed", "The team of a completed or archived work can't change."
        )
    if team_revision != context.work.team_revision:
        raise _conflict(
            "team_revision_changed",
            "The team changed after you opened it. Check it and try again.",
            current_revision=context.work.team_revision,
        )


def _replay(
    connection: Connection,
    principal: Principal,
    idempotency_key: str,
    *,
    context: TeamContext,
    command: str,
    payload: dict[str, Any],
    base_revision: int,
) -> TeamChange | None:
    """The recorded result of an exact retry; a key reused for anything else conflicts."""
    row = (
        connection.execute(
            select(team_commands).where(
                team_commands.c.actor_user_id == principal.user_id,
                team_commands.c.idempotency_key == idempotency_key,
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    if (
        row["research_work_id"] == context.work.id
        and row["command"] == command
        and row["payload"] == payload
        and row["base_revision"] == base_revision
    ):
        return TeamChange(
            team_revision=base_revision + 1,
            result_id=row["result_id"],
            replaced_id=row["replaced_id"],
            created=False,
        )
    raise _conflict(
        "idempotency_key_reused", "This idempotency key was already used for a different request."
    )


def _record(
    connection: Connection,
    principal: Principal,
    idempotency_key: str,
    *,
    context: TeamContext,
    command: str,
    payload: dict[str, Any],
    base_revision: int,
    result_id: UUID,
    replaced_id: UUID | None,
    now: datetime,
) -> TeamChange:
    connection.execute(
        team_commands.insert().values(
            id=uuid4(),
            research_work_id=context.work.id,
            actor_user_id=principal.user_id,
            idempotency_key=idempotency_key,
            command=command,
            payload=payload,
            base_revision=base_revision,
            result_id=result_id,
            replaced_id=replaced_id,
            occurred_at=now,
        )
    )
    revision = advance_team_revision(connection, context.work)
    return TeamChange(
        team_revision=revision, result_id=result_id, replaced_id=replaced_id, created=True
    )


def _correlation_id() -> UUID:
    current = current_correlation_id()
    return UUID(current) if current is not None else uuid4()


def _audit(
    connection: Connection,
    principal: Principal,
    context: TeamContext,
    action: str,
    now: datetime,
    **details: Any,
) -> None:
    record_audit(
        connection,
        action=action,
        resource_type="research_work",
        resource_id=context.work.id,
        actor_user_id=principal.user_id,
        actor_role=None if principal.active_role is None else principal.active_role.role_code,
        occurred_at=now,
        details={
            "department_id": str(context.work.department_id),
            "faculty_id": str(context.department.faculty_id),
            "previous_team_revision": context.work.team_revision,
            "team_revision": context.work.team_revision + 1,
            **details,
        },
    )


def _assignment_event(
    connection: Connection,
    principal: Principal,
    context: TeamContext,
    event_type: str,
    *,
    assignment_id: UUID,
    role: str,
    user_id: UUID,
    replaces_id: UUID | None,
    now: datetime,
) -> None:
    append_outbox_event(
        connection,
        assignment_changed(
            event_type,
            research_work_id=context.work.id,
            assignment_id=assignment_id,
            role=role,
            user_id=user_id,
            department_id=context.work.department_id,
            owner_user_id=context.work.owner_user_id,
            replaces_id=replaces_id,
            actor_user_id=principal.user_id,
            occurred_at=now,
            correlation_id=_correlation_id(),
        ),
        now=now,
    )


def _end_assignment(
    connection: Connection,
    principal: Principal,
    context: TeamContext,
    assignment: Assignment,
    reason: str,
    now: datetime,
) -> None:
    end_assignment_row(connection, assignment.id, actor=principal.user_id, reason=reason, now=now)
    _audit(
        connection,
        principal,
        context,
        "research_work.assignment_ended",
        now,
        assignment_id=str(assignment.id),
        role=assignment.role,
        user_id=str(assignment.user_id),
        was_eligible=assignment.id not in context.team.ineligible,
        reason_recorded=True,
    )
    _assignment_event(
        connection,
        principal,
        context,
        ASSIGNMENT_ENDED,
        assignment_id=assignment.id,
        role=assignment.role,
        user_id=assignment.user_id,
        replaces_id=None,
        now=now,
    )


def assign(
    connection: Connection,
    principal: Principal,
    research_work_id: UUID,
    *,
    role: AssignmentRole,
    user_id: UUID,
    replaces_id: UUID | None,
    reason: str | None,
    team_revision: int,
    idempotency_key: str,
    now: datetime,
) -> TeamChange:
    """Assign a supervisor or examiner, or replace the current one atomically."""
    reason = normalize_reason(reason)
    payload: dict[str, Any] = {
        "role": role,
        "user_id": str(user_id),
        "replaces_id": None if replaces_id is None else str(replaces_id),
        "reason": reason,
    }
    context = team_context(connection, principal, research_work_id, now=now, lock=True)
    replay = _replay(
        connection,
        principal,
        idempotency_key,
        context=context,
        command="assign",
        payload=payload,
        base_revision=team_revision,
    )
    if replay is not None:
        return replay
    _govern(context)
    work, team = context.work, context.team
    problems: list[dict[str, str]] = []
    if replaces_id is not None:
        problems += _reason_problems(reason)
    elif reason is not None:
        problems.append({"field": "reason", "message": "A reason is only needed when replacing."})
    if not holds_role(connection, user_id, ROLE_CODES[role], work.department_id, now=now):
        problems.append(
            {
                "field": "user_id",
                "message": f"Choose someone who holds the {ROLE_NAMES[role]} role in "
                f"{context.department.name}.",
            }
        )
    _invalid(problems)
    _current(context, team_revision)

    current = team.active_assignment(role)
    if user_id == work.owner_user_id:
        raise _conflict(
            "assignment_conflict",
            "The researcher who owns this work can't be its supervisor or examiner.",
        )
    if team.participation_of(user_id) is not None:
        raise _conflict(
            "assignment_conflict",
            "A co-researcher on this work can't be its supervisor or examiner.",
        )
    if current is not None and current.user_id == user_id:
        raise _conflict("assignment_conflict", f"This person is already the {role} of this work.")
    if replaces_id is None and current is not None:
        raise _conflict(
            "assignment_role_filled",
            f"This work already has a {role}. Replace them instead.",
            assignment_id=str(current.id),
        )
    if replaces_id is not None and (current is None or current.id != replaces_id):
        raise _conflict(
            "assignment_not_active", "The assignment you are replacing is no longer active."
        )

    if replaces_id is not None:
        # Validated above: the replaced assignment is the active one, with a reason.
        assert current is not None and reason is not None
        _end_assignment(connection, principal, context, current, reason, now)
    assignment_id = insert_assignment(
        connection,
        work.id,
        user_id,
        role,
        actor=principal.user_id,
        replaces_id=replaces_id,
        now=now,
    )
    _audit(
        connection,
        principal,
        context,
        "research_work.assignment_started",
        now,
        assignment_id=str(assignment_id),
        role=role,
        user_id=str(user_id),
        replaces_id=payload["replaces_id"],
    )
    _assignment_event(
        connection,
        principal,
        context,
        ASSIGNED_EVENTS[role],
        assignment_id=assignment_id,
        role=role,
        user_id=user_id,
        replaces_id=replaces_id,
        now=now,
    )
    return _record(
        connection,
        principal,
        idempotency_key,
        context=context,
        command="assign",
        payload=payload,
        base_revision=team_revision,
        result_id=assignment_id,
        replaced_id=replaces_id,
        now=now,
    )


def end_assignment(
    connection: Connection,
    principal: Principal,
    research_work_id: UUID,
    assignment_id: UUID,
    *,
    reason: str | None,
    team_revision: int,
    idempotency_key: str,
    now: datetime,
) -> TeamChange:
    """End a supervisor's or examiner's assignment; the record stays in the history."""
    reason = normalize_reason(reason)
    payload: dict[str, Any] = {"assignment_id": str(assignment_id), "reason": reason}
    context = team_context(connection, principal, research_work_id, now=now, lock=True)
    replay = _replay(
        connection,
        principal,
        idempotency_key,
        context=context,
        command="end_assignment",
        payload=payload,
        base_revision=team_revision,
    )
    if replay is not None:
        return replay
    _govern(context)
    assignment = next((item for item in context.team.assignments if item.id == assignment_id), None)
    if assignment is None:
        raise _not_found()
    _invalid(_reason_problems(reason))
    _current(context, team_revision)
    if assignment.ended_at is not None:
        raise _conflict("assignment_not_active", "This assignment has already ended.")
    assert reason is not None
    _end_assignment(connection, principal, context, assignment, reason, now)
    return _record(
        connection,
        principal,
        idempotency_key,
        context=context,
        command="end_assignment",
        payload=payload,
        base_revision=team_revision,
        result_id=assignment.id,
        replaced_id=None,
        now=now,
    )


def _participant_event(
    connection: Connection,
    principal: Principal,
    context: TeamContext,
    event_type: str,
    *,
    participant_id: UUID,
    user_id: UUID,
    now: datetime,
) -> None:
    append_outbox_event(
        connection,
        participant_changed(
            event_type,
            research_work_id=context.work.id,
            participant_id=participant_id,
            contribution_role="co_researcher",
            user_id=user_id,
            department_id=context.work.department_id,
            owner_user_id=context.work.owner_user_id,
            actor_user_id=principal.user_id,
            occurred_at=now,
            correlation_id=_correlation_id(),
        ),
        now=now,
    )


def add_participant(
    connection: Connection,
    principal: Principal,
    research_work_id: UUID,
    *,
    user_id: UUID,
    team_revision: int,
    idempotency_key: str,
    now: datetime,
) -> TeamChange:
    """Add a co-researcher, who can view the work and has no workflow authority."""
    payload: dict[str, Any] = {"user_id": str(user_id)}
    context = team_context(connection, principal, research_work_id, now=now, lock=True)
    replay = _replay(
        connection,
        principal,
        idempotency_key,
        context=context,
        command="add_participant",
        payload=payload,
        base_revision=team_revision,
    )
    if replay is not None:
        return replay
    _govern(context)
    work, team = context.work, context.team
    if not holds_role(
        connection, user_id, ROLE_CODES["co_researcher"], work.department_id, now=now
    ):
        _invalid(
            [
                {
                    "field": "user_id",
                    "message": "Choose someone who holds the Researcher role in "
                    f"{context.department.name}.",
                }
            ]
        )
    _current(context, team_revision)
    if user_id == work.owner_user_id:
        raise _conflict("participant_conflict", "This person is already the lead researcher.")
    if team.participation_of(user_id) is not None:
        raise _conflict("participant_conflict", "This person is already a co-researcher.")
    held = team.assignment_of(user_id)
    if held is not None:
        raise _conflict(
            "participant_conflict",
            f"This work's {held.role} can't also be a co-researcher.",
        )
    participant_id = insert_participant(
        connection, work.id, user_id, actor=principal.user_id, now=now
    )
    _audit(
        connection,
        principal,
        context,
        "research_work.participant_added",
        now,
        participant_id=str(participant_id),
        contribution_role="co_researcher",
        user_id=str(user_id),
    )
    _participant_event(
        connection,
        principal,
        context,
        PARTICIPANT_ADDED,
        participant_id=participant_id,
        user_id=user_id,
        now=now,
    )
    return _record(
        connection,
        principal,
        idempotency_key,
        context=context,
        command="add_participant",
        payload=payload,
        base_revision=team_revision,
        result_id=participant_id,
        replaced_id=None,
        now=now,
    )


def end_participant(
    connection: Connection,
    principal: Principal,
    research_work_id: UUID,
    participant_id: UUID,
    *,
    reason: str | None,
    team_revision: int,
    idempotency_key: str,
    now: datetime,
) -> TeamChange:
    """End a co-researcher's participation; the lead researcher can't be ended."""
    reason = normalize_reason(reason)
    payload: dict[str, Any] = {"participant_id": str(participant_id), "reason": reason}
    context = team_context(connection, principal, research_work_id, now=now, lock=True)
    replay = _replay(
        connection,
        principal,
        idempotency_key,
        context=context,
        command="end_participant",
        payload=payload,
        base_revision=team_revision,
    )
    if replay is not None:
        return replay
    _govern(context)
    participant = next(
        (item for item in context.team.participants if item.id == participant_id), None
    )
    if participant is None:
        raise _not_found()
    if participant.contribution_role == "lead":
        raise _conflict(
            "lead_researcher_fixed",
            "The lead researcher is managed by the system and can't be ended.",
        )
    _invalid(_reason_problems(reason))
    _current(context, team_revision)
    if participant.ended_at is not None:
        raise _conflict("participant_not_active", "This participation has already ended.")
    assert reason is not None
    end_participant_row(connection, participant.id, actor=principal.user_id, reason=reason, now=now)
    _audit(
        connection,
        principal,
        context,
        "research_work.participant_ended",
        now,
        participant_id=str(participant.id),
        contribution_role=participant.contribution_role,
        user_id=str(participant.user_id),
        reason_recorded=True,
    )
    _participant_event(
        connection,
        principal,
        context,
        PARTICIPANT_ENDED,
        participant_id=participant.id,
        user_id=participant.user_id,
        now=now,
    )
    return _record(
        connection,
        principal,
        idempotency_key,
        context=context,
        command="end_participant",
        payload=payload,
        base_revision=team_revision,
        result_id=participant.id,
        replaced_id=None,
        now=now,
    )


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def candidates(
    connection: Connection,
    principal: Principal,
    research_work_id: UUID,
    *,
    position: CandidateFor,
    search: str,
    page: int,
    page_size: int,
    now: datetime,
) -> tuple[list[tuple[UUID, str]], int]:
    """People the coordinator may add in this position: an identifier and a name only.

    The owner and active co-researchers are left out, as is whoever already holds this
    position. A supervisor may also be the examiner (RM-100), but an assignee may not be a
    co-researcher.
    """
    context = team_context(connection, principal, research_work_id, now=now)
    _govern(context)
    team = context.team
    taken: set[UUID] = {context.work.owner_user_id}
    taken |= {item.user_id for item in team.participants if item.ended_at is None}
    taken |= {
        item.user_id
        for item in team.assignments
        if item.ended_at is None and (position == "co_researcher" or item.role == position)
    }
    holders = role_holders(ROLE_CODES[position], now=now).subquery()
    people = (
        select(holders.c.user_id, holders.c.display_name)
        .where(
            holders.c.department_id == context.work.department_id,
            holders.c.user_id.not_in(taken),
        )
        .distinct()
    )
    needle = search.strip()
    if needle:
        people = people.where(
            holders.c.display_name.ilike(f"%{_escape_like(needle)}%", escape="\\")
        )
    listed = people.subquery()
    total = connection.execute(select(func.count()).select_from(listed)).scalar_one()
    rows = connection.execute(
        select(listed.c.user_id, listed.c.display_name)
        .order_by(listed.c.display_name, listed.c.user_id)
        .limit(page_size)
        .offset((page - 1) * page_size)
    ).all()
    return [(row[0], row[1]) for row in rows], total


def people_names(connection: Connection, team: Team) -> dict[UUID, str]:
    """Display names of everyone the team's records mention."""
    ids: set[UUID] = set()
    for participant in team.participants:
        ids |= {participant.user_id, *filter(None, (participant.added_by, participant.ended_by))}
    for assignment in team.assignments:
        ids |= {assignment.user_id, assignment.assigned_by}
        if assignment.ended_by is not None:
            ids.add(assignment.ended_by)
    return display_names(connection, ids)


__all__: Sequence[str] = [
    "Assignment",
    "Participant",
    "TeamChange",
    "TeamContext",
    "TeamRuleError",
    "add_participant",
    "assign",
    "candidates",
    "end_assignment",
    "end_participant",
    "people_names",
    "team_context",
]
