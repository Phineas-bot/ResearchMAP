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
    proposal_id: UUID,
    version_id: UUID,
    decision_id: UUID,
    department_id: UUID,
    research_type: str,
    owner_user_id: UUID,
    actor_user_id: UUID,
    created_at: datetime,
    correlation_id: UUID,
) -> OutboxMessage:
    """An approved proposal revision became this ResearchWork."""
    return OutboxMessage(
        event_type=RESEARCH_WORK_CREATED,
        event_version=1,
        aggregate_type="research_work",
        aggregate_id=research_work_id,
        actor=f"user:{actor_user_id}",
        correlation_id=correlation_id,
        payload={
            "research_work_id": str(research_work_id),
            "proposal_id": str(proposal_id),
            "version_id": str(version_id),
            "decision_id": str(decision_id),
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
