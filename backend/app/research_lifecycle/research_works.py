"""ResearchWork: the canonical research record an approved proposal becomes (ADR-010).

A proposal decision moves the proposal to its next state here. Approval also creates
exactly one ResearchWork, built from the exact approved revision rather than from the
proposal's mutable head, with the proposal, revision and decision it came from. In the
same transaction the ResearchWork starts its one workflow, pinned to the research
type's active template version.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, select, update

from app.governance_audit.public import record_audit
from app.identity.public import Principal
from app.research_lifecycle.events import research_work_created
from app.research_lifecycle.proposals import FINAL_STATUSES, Proposal, versions_by_id
from app.research_lifecycle.tables import research_proposals, research_works
from app.research_lifecycle.team import add_lead, insert_assignment, insert_participant
from app.research_lifecycle.workflows import start_workflow
from app.system.observability import current_correlation_id
from app.system.work import append_outbox_event

Outcome = Literal["approve", "request_revision", "reject"]
NEXT_STATUS: dict[str, str] = {
    "approve": "approved",
    "request_revision": "revision_requested",
    "reject": "rejected",
}


@dataclass(frozen=True, slots=True)
class ResearchWork:
    id: UUID
    # None only for an imported work (origin IMPORT), which has no proposal (ADR-014).
    proposal_id: UUID | None
    proposal_version_id: UUID | None
    decision_id: UUID | None
    owner_user_id: UUID
    department_id: UUID
    research_type: str
    title: str
    status: str
    created_by: UUID
    created_at: datetime
    team_revision: int = 0
    origin: str = "PROPOSAL"
    import_reference: str | None = None
    semester_id: UUID | None = None


def _research_work(row: RowMapping) -> ResearchWork:
    return ResearchWork(
        id=row["id"],
        proposal_id=row["proposal_id"],
        proposal_version_id=row["proposal_version_id"],
        decision_id=row["decision_id"],
        owner_user_id=row["owner_user_id"],
        department_id=row["department_id"],
        research_type=row["research_type"],
        title=row["title"],
        status=row["status"],
        created_by=row["created_by"],
        created_at=row["created_at"],
        team_revision=row["team_revision"],
        origin=row["origin"],
        import_reference=row["import_reference"],
        semester_id=row["semester_id"],
    )


def research_work_for(connection: Connection, proposal_id: UUID) -> ResearchWork | None:
    row = (
        connection.execute(
            select(research_works).where(research_works.c.proposal_id == proposal_id)
        )
        .mappings()
        .first()
    )
    return None if row is None else _research_work(row)


def get_research_work(
    connection: Connection, research_work_id: UUID, *, lock: bool = False
) -> ResearchWork | None:
    """The work; ``lock`` holds its row until the transaction ends, for team changes."""
    statement = select(research_works).where(research_works.c.id == research_work_id)
    if lock:
        statement = statement.with_for_update()
    row = connection.execute(statement).mappings().first()
    return None if row is None else _research_work(row)


def advance_team_revision(connection: Connection, work: ResearchWork) -> int:
    """Count one team change on the locked work; returns the new revision."""
    revision = work.team_revision + 1
    connection.execute(
        update(research_works).where(research_works.c.id == work.id).values(team_revision=revision)
    )
    return revision


def set_work_status(connection: Connection, research_work_id: UUID, status: str) -> None:
    """Follow the workflow into ``completed`` or ``archived``; provenance never changes."""
    connection.execute(
        update(research_works).where(research_works.c.id == research_work_id).values(status=status)
    )


def _correlation_id() -> UUID:
    current = current_correlation_id()
    return UUID(current) if current is not None else uuid4()


def apply_decision(
    connection: Connection,
    proposal: Proposal,
    *,
    outcome: Outcome,
    decision_id: UUID,
    actor: Principal,
    policy_version: str,
    now: datetime,
) -> ResearchWork | None:
    """Move a locked, submitted proposal to the decision's state.

    The caller has locked the proposal row, checked the actor's authority and recorded
    the decision. On approval this creates the proposal's one ResearchWork, from the
    exact approved revision.
    """
    assert proposal.status == "submitted" and proposal.submitted_version_id is not None
    next_status = NEXT_STATUS[outcome]
    connection.execute(
        update(research_proposals)
        .where(research_proposals.c.id == proposal.id)
        .values(
            status=next_status,
            updated_at=now,
            decided_at=now if next_status in FINAL_STATUSES else None,
        )
    )
    if outcome != "approve":
        return None

    revision = versions_by_id(connection, [proposal.submitted_version_id])[
        proposal.submitted_version_id
    ]
    work = ResearchWork(
        id=uuid4(),
        proposal_id=proposal.id,
        proposal_version_id=revision.id,
        decision_id=decision_id,
        owner_user_id=proposal.owner_user_id,
        department_id=proposal.department_id,
        research_type=proposal.research_type,
        title=revision.content.title,
        status="active",
        created_by=actor.user_id,
        created_at=now,
        semester_id=proposal.semester_id,
    )
    connection.execute(
        research_works.insert().values(
            id=work.id,
            proposal_id=work.proposal_id,
            proposal_version_id=work.proposal_version_id,
            decision_id=work.decision_id,
            owner_user_id=work.owner_user_id,
            department_id=work.department_id,
            research_type=work.research_type,
            title=work.title,
            status=work.status,
            created_by=work.created_by,
            created_at=work.created_at,
            semester_id=work.semester_id,
        )
    )
    actor_role = None if actor.active_role is None else actor.active_role.role_code
    add_lead(connection, work.id, work.owner_user_id, now=now)
    template, _ = start_workflow(
        connection,
        research_work_id=work.id,
        research_type=work.research_type,
        actor_user_id=actor.user_id,
        actor_role=actor_role,
        now=now,
    )
    record_audit(
        connection,
        action="research_work.created",
        resource_type="research_work",
        resource_id=work.id,
        actor_user_id=actor.user_id,
        actor_role=actor_role,
        occurred_at=now,
        details={
            "proposal_id": str(work.proposal_id),
            "version_id": str(work.proposal_version_id),
            "version_number": revision.version_number,
            "decision_id": str(decision_id),
            "department_id": str(work.department_id),
            "research_type": work.research_type,
            "policy_version": policy_version,
            "workflow_template_id": str(template.id),
            "workflow_template_version": template.version,
            "workflow_stage": template.stages[0].code,
        },
    )
    append_outbox_event(
        connection,
        research_work_created(
            research_work_id=work.id,
            proposal_id=work.proposal_id,
            version_id=work.proposal_version_id,
            decision_id=decision_id,
            department_id=work.department_id,
            research_type=work.research_type,
            owner_user_id=work.owner_user_id,
            actor_user_id=actor.user_id,
            created_at=now,
            correlation_id=_correlation_id(),
        ),
        now=now,
    )
    return work


@dataclass(frozen=True, slots=True)
class ImportedWork:
    """One validated, approved historical record to become a ResearchWork (RM-082)."""

    import_reference: str
    research_type: str
    title: str
    department_id: UUID
    owner_user_id: UUID
    status: Literal["completed", "archived"]
    co_researcher_ids: tuple[UUID, ...]
    supervisor_id: UUID | None


def import_research_work(
    connection: Connection,
    record: ImportedWork,
    *,
    importer_id: UUID,
    now: datetime,
) -> UUID:
    """Create an imported ResearchWork in the caller's transaction (ADR-014).

    The work has no proposal, revision or decision: none was made, and none is invented.
    It names its import record instead, and its workflow starts on the research type's
    historical-import template at the stage the record reached, so it can still be
    archived through the normal workflow. The unique import reference keeps a retried
    commit to one work.
    """
    work_id = uuid4()
    connection.execute(
        research_works.insert().values(
            id=work_id,
            proposal_id=None,
            proposal_version_id=None,
            decision_id=None,
            origin="IMPORT",
            import_reference=record.import_reference,
            owner_user_id=record.owner_user_id,
            department_id=record.department_id,
            research_type=record.research_type,
            title=record.title,
            status=record.status,
            created_by=importer_id,
            created_at=now,
        )
    )
    add_lead(connection, work_id, record.owner_user_id, now=now)
    for user_id in record.co_researcher_ids:
        insert_participant(connection, work_id, user_id, actor=importer_id, now=now)
    if record.supervisor_id is not None:
        insert_assignment(
            connection,
            work_id,
            record.supervisor_id,
            "supervisor",
            actor=importer_id,
            replaces_id=None,
            now=now,
        )
    template, _ = start_workflow(
        connection,
        research_work_id=work_id,
        research_type=record.research_type,
        actor_user_id=importer_id,
        actor_role="research_administrator",
        now=now,
        purpose="HISTORICAL_IMPORT",
        start_stage_code="COMPLETED" if record.status == "completed" else "ARCHIVED",
    )
    record_audit(
        connection,
        action="research_work.imported",
        resource_type="research_work",
        resource_id=work_id,
        actor_user_id=importer_id,
        actor_role="research_administrator",
        occurred_at=now,
        details={
            "import_reference": record.import_reference,
            "department_id": str(record.department_id),
            "research_type": record.research_type,
            "status": record.status,
            "co_researchers": len(record.co_researcher_ids),
            "supervisor": record.supervisor_id is not None,
            "workflow_template_id": str(template.id),
            "workflow_template_version": template.version,
        },
    )
    append_outbox_event(
        connection,
        research_work_created(
            research_work_id=work_id,
            proposal_id=None,
            version_id=None,
            decision_id=None,
            department_id=record.department_id,
            research_type=record.research_type,
            owner_user_id=record.owner_user_id,
            actor_user_id=importer_id,
            created_at=now,
            correlation_id=_correlation_id(),
            origin="IMPORT",
        ),
        now=now,
    )
    return work_id
