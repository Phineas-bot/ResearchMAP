"""Domain events published by the research lifecycle module.

Other modules subscribe to these through the transactional outbox. Payloads carry
identifiers only: never proposal titles, abstracts or other research content.
"""

from datetime import datetime
from uuid import UUID

from app.system.work import OutboxMessage

PROPOSAL_SUBMITTED = "research_lifecycle.proposal_submitted"


def proposal_submitted(
    *,
    proposal_id: UUID,
    version_id: UUID,
    version_number: int,
    department_id: UUID,
    research_type: str,
    owner_user_id: UUID,
    actor_user_id: UUID,
    submitted_at: datetime,
    correlation_id: UUID,
) -> OutboxMessage:
    """A researcher submitted this exact proposal revision for review."""
    return OutboxMessage(
        event_type=PROPOSAL_SUBMITTED,
        event_version=1,
        aggregate_type="research_proposal",
        aggregate_id=proposal_id,
        actor=f"user:{actor_user_id}",
        correlation_id=correlation_id,
        payload={
            "proposal_id": str(proposal_id),
            "version_id": str(version_id),
            "version_number": version_number,
            "department_id": str(department_id),
            "research_type": research_type,
            "owner_user_id": str(owner_user_id),
            "submitted_at": submitted_at.isoformat(),
        },
    )


RESEARCH_WORK_CREATED = "research_lifecycle.research_work_created"


def research_work_created(
    *,
    research_work_id: UUID,
    proposal_id: UUID | None,
    version_id: UUID | None,
    decision_id: UUID | None,
    department_id: UUID,
    research_type: str,
    owner_user_id: UUID,
    actor_user_id: UUID,
    created_at: datetime,
    correlation_id: UUID,
    origin: str = "PROPOSAL",
) -> OutboxMessage:
    """An approved proposal revision became this ResearchWork, or history was imported.

    An imported work (`origin` IMPORT) has no proposal, revision or decision.
    """
    return OutboxMessage(
        event_type=RESEARCH_WORK_CREATED,
        event_version=1,
        aggregate_type="research_work",
        aggregate_id=research_work_id,
        actor=f"user:{actor_user_id}",
        correlation_id=correlation_id,
        payload={
            "research_work_id": str(research_work_id),
            "origin": origin,
            "proposal_id": None if proposal_id is None else str(proposal_id),
            "version_id": None if version_id is None else str(version_id),
            "decision_id": None if decision_id is None else str(decision_id),
            "department_id": str(department_id),
            "research_type": research_type,
            "owner_user_id": str(owner_user_id),
            "created_at": created_at.isoformat(),
        },
    )


WORKFLOW_TRANSITIONED = "research_lifecycle.workflow_transitioned"


def workflow_transitioned(
    *,
    research_work_id: UUID,
    instance_id: UUID,
    template_id: UUID,
    template_version: int,
    action: str,
    from_stage: str,
    to_stage: str,
    revision: int,
    department_id: UUID,
    owner_user_id: UUID,
    actor_user_id: UUID,
    occurred_at: datetime,
    correlation_id: UUID,
) -> OutboxMessage:
    """A ResearchWork's workflow moved to another stage. Comments stay out of events."""
    return OutboxMessage(
        event_type=WORKFLOW_TRANSITIONED,
        event_version=1,
        aggregate_type="research_work",
        aggregate_id=research_work_id,
        actor=f"user:{actor_user_id}",
        correlation_id=correlation_id,
        payload={
            "research_work_id": str(research_work_id),
            "workflow_instance_id": str(instance_id),
            "template_id": str(template_id),
            "template_version": template_version,
            "action": action,
            "from_stage": from_stage,
            "to_stage": to_stage,
            "revision": revision,
            "department_id": str(department_id),
            "owner_user_id": str(owner_user_id),
            "occurred_at": occurred_at.isoformat(),
        },
    )


# Team events (RM-025). Reasons stay in the protected records, never in payloads.
SUPERVISOR_ASSIGNED = "research_lifecycle.supervisor_assigned"
EXAMINER_ASSIGNED = "research_lifecycle.examiner_assigned"
ASSIGNMENT_ENDED = "research_lifecycle.assignment_ended"
PARTICIPANT_ADDED = "research_lifecycle.participant_added"
PARTICIPANT_ENDED = "research_lifecycle.participant_ended"
ASSIGNED_EVENTS = {"supervisor": SUPERVISOR_ASSIGNED, "examiner": EXAMINER_ASSIGNED}


def assignment_changed(
    event_type: str,
    *,
    research_work_id: UUID,
    assignment_id: UUID,
    role: str,
    user_id: UUID,
    department_id: UUID,
    owner_user_id: UUID,
    replaces_id: UUID | None,
    actor_user_id: UUID,
    occurred_at: datetime,
    correlation_id: UUID,
) -> OutboxMessage:
    """A supervisor or examiner was assigned to a ResearchWork, or an assignment ended."""
    return OutboxMessage(
        event_type=event_type,
        event_version=1,
        aggregate_type="research_work",
        aggregate_id=research_work_id,
        actor=f"user:{actor_user_id}",
        correlation_id=correlation_id,
        payload={
            "research_work_id": str(research_work_id),
            "assignment_id": str(assignment_id),
            "role": role,
            "user_id": str(user_id),
            "department_id": str(department_id),
            "owner_user_id": str(owner_user_id),
            "replaces_assignment_id": None if replaces_id is None else str(replaces_id),
            "occurred_at": occurred_at.isoformat(),
        },
    )


def participant_changed(
    event_type: str,
    *,
    research_work_id: UUID,
    participant_id: UUID,
    contribution_role: str,
    user_id: UUID,
    department_id: UUID,
    owner_user_id: UUID,
    actor_user_id: UUID,
    occurred_at: datetime,
    correlation_id: UUID,
) -> OutboxMessage:
    """A co-researcher joined a ResearchWork, or their participation ended."""
    return OutboxMessage(
        event_type=event_type,
        event_version=1,
        aggregate_type="research_work",
        aggregate_id=research_work_id,
        actor=f"user:{actor_user_id}",
        correlation_id=correlation_id,
        payload={
            "research_work_id": str(research_work_id),
            "participant_id": str(participant_id),
            "contribution_role": contribution_role,
            "user_id": str(user_id),
            "department_id": str(department_id),
            "owner_user_id": str(owner_user_id),
            "occurred_at": occurred_at.isoformat(),
        },
    )
