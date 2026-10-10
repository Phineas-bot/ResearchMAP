"""ResearchWork teams: participants, and supervisor and examiner assignments (RM-025).

``research_lifecycle`` owns ResearchWork-level participants, supervisors and examiners;
``review_supervision`` owns assignments to review a specific submission (RM-041).

- The lead researcher is the owner. The system records them with every ResearchWork,
  and the participation never ends.
- An assignment gives authority only while its holder also has the matching role in the
  work's department now. Otherwise it is ineligible and counts as missing.
- History is never overwritten: ending a participation or an assignment records when,
  by whom and why, once.

This module holds the records and their persistence. The rules for changing a team live
in ``team_service``.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, select, update

from app.identity.public import role_holders
from app.research_lifecycle.tables import research_participants, work_assignments

AssignmentRole = Literal["supervisor", "examiner"]
ContributionRole = Literal["lead", "co_researcher"]
# The institutional role each team position needs in the work's department. Supervisors
# also examine (RM-100), so both positions are filled from Supervisor role holders.
ROLE_CODES: dict[str, str] = {
    "supervisor": "supervisor",
    "examiner": "supervisor",
    "co_researcher": "researcher",
}


@dataclass(frozen=True, slots=True)
class Participant:
    id: UUID
    research_work_id: UUID
    user_id: UUID
    contribution_role: ContributionRole
    started_at: datetime
    added_by: UUID | None
    ended_at: datetime | None
    ended_by: UUID | None
    end_reason: str | None


@dataclass(frozen=True, slots=True)
class Assignment:
    id: UUID
    research_work_id: UUID
    user_id: UUID
    role: AssignmentRole
    started_at: datetime
    assigned_by: UUID
    replaces_id: UUID | None
    ended_at: datetime | None
    ended_by: UUID | None
    end_reason: str | None


@dataclass(frozen=True, slots=True)
class Team:
    participants: tuple[Participant, ...]
    assignments: tuple[Assignment, ...]
    # Active assignments whose holder no longer has the matching role in the department.
    ineligible: frozenset[UUID]

    def active_assignment(self, role: str) -> Assignment | None:
        return next(
            (item for item in self.assignments if item.role == role and item.ended_at is None),
            None,
        )

    def eligible_assignment(self, role: str) -> Assignment | None:
        """The active assignment of this role that currently gives authority, if any."""
        found = self.active_assignment(role)
        return None if found is None or found.id in self.ineligible else found

    def assignment_of(self, user_id: UUID) -> Assignment | None:
        """One of the person's active assignments on this work, if any."""
        return next(
            (
                item
                for item in self.assignments
                if item.user_id == user_id and item.ended_at is None
            ),
            None,
        )

    def participation_of(self, user_id: UUID) -> Participant | None:
        """The person's active participation on this work, if any."""
        return next(
            (
                item
                for item in self.participants
                if item.user_id == user_id and item.ended_at is None
            ),
            None,
        )


def _participant(row: RowMapping) -> Participant:
    return Participant(
        id=row["id"],
        research_work_id=row["research_work_id"],
        user_id=row["user_id"],
        contribution_role=row["contribution_role"],
        started_at=row["started_at"],
        added_by=row["added_by"],
        ended_at=row["ended_at"],
        ended_by=row["ended_by"],
        end_reason=row["end_reason"],
    )


def _assignment(row: RowMapping) -> Assignment:
    return Assignment(
        id=row["id"],
        research_work_id=row["research_work_id"],
        user_id=row["user_id"],
        role=row["role"],
        started_at=row["started_at"],
        assigned_by=row["assigned_by"],
        replaces_id=row["replaces_id"],
        ended_at=row["ended_at"],
        ended_by=row["ended_by"],
        end_reason=row["end_reason"],
    )


def holds_role(
    connection: Connection, user_id: UUID, role_code: str, department_id: UUID, *, now: datetime
) -> bool:
    """Whether the person holds this role in the department now."""
    holders = role_holders(role_code, now=now).subquery()
    return (
        connection.execute(
            select(holders.c.user_id)
            .where(holders.c.user_id == user_id, holders.c.department_id == department_id)
            .limit(1)
        ).first()
        is not None
    )


def load_team(
    connection: Connection, research_work_id: UUID, department_id: UUID, *, now: datetime
) -> Team:
    """Everyone who took part in the work, oldest first, with current eligibility."""
    participants = tuple(
        _participant(row)
        for row in connection.execute(
            select(research_participants)
            .where(research_participants.c.research_work_id == research_work_id)
            .order_by(research_participants.c.started_at, research_participants.c.id)
        ).mappings()
    )
    assignments = tuple(
        _assignment(row)
        for row in connection.execute(
            select(work_assignments)
            .where(work_assignments.c.research_work_id == research_work_id)
            .order_by(work_assignments.c.started_at, work_assignments.c.id)
        ).mappings()
    )
    ineligible = frozenset(
        item.id
        for item in assignments
        if item.ended_at is None
        and not holds_role(connection, item.user_id, ROLE_CODES[item.role], department_id, now=now)
    )
    return Team(participants=participants, assignments=assignments, ineligible=ineligible)


def participant_by_id(connection: Connection, participant_id: UUID) -> Participant | None:
    row = (
        connection.execute(
            select(research_participants).where(research_participants.c.id == participant_id)
        )
        .mappings()
        .first()
    )
    return None if row is None else _participant(row)


def assignment_by_id(connection: Connection, assignment_id: UUID) -> Assignment | None:
    row = (
        connection.execute(select(work_assignments).where(work_assignments.c.id == assignment_id))
        .mappings()
        .first()
    )
    return None if row is None else _assignment(row)


def add_lead(connection: Connection, research_work_id: UUID, owner: UUID, *, now: datetime) -> None:
    """Record the owner as lead researcher; the system manages this participation."""
    connection.execute(
        research_participants.insert().values(
            id=uuid4(),
            research_work_id=research_work_id,
            user_id=owner,
            contribution_role="lead",
            started_at=now,
        )
    )


def insert_participant(
    connection: Connection, research_work_id: UUID, user_id: UUID, *, actor: UUID, now: datetime
) -> UUID:
    participant_id = uuid4()
    connection.execute(
        research_participants.insert().values(
            id=participant_id,
            research_work_id=research_work_id,
            user_id=user_id,
            contribution_role="co_researcher",
            started_at=now,
            added_by=actor,
        )
    )
    return participant_id


def end_participant_row(
    connection: Connection, participant_id: UUID, *, actor: UUID, reason: str, now: datetime
) -> None:
    connection.execute(
        update(research_participants)
        .where(research_participants.c.id == participant_id)
        .values(ended_at=now, ended_by=actor, end_reason=reason)
    )


def insert_assignment(
    connection: Connection,
    research_work_id: UUID,
    user_id: UUID,
    role: str,
    *,
    actor: UUID,
    replaces_id: UUID | None,
    now: datetime,
) -> UUID:
    assignment_id = uuid4()
    connection.execute(
        work_assignments.insert().values(
            id=assignment_id,
            research_work_id=research_work_id,
            user_id=user_id,
            role=role,
            started_at=now,
            assigned_by=actor,
            replaces_id=replaces_id,
        )
    )
    return assignment_id


def end_assignment_row(
    connection: Connection, assignment_id: UUID, *, actor: UUID, reason: str, now: datetime
) -> None:
    connection.execute(
        update(work_assignments)
        .where(work_assignments.c.id == assignment_id)
        .values(ended_at=now, ended_by=actor, end_reason=reason)
    )
