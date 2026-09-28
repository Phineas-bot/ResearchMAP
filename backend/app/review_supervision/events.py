"""Domain events published by the review and supervision module.

Payloads carry identifiers and outcomes only, never rationale or research content.
"""

from datetime import datetime
from uuid import UUID

from app.system.work import OutboxMessage

PROPOSAL_DECIDED = "review_supervision.proposal_decided"


def proposal_decided(
    *,
    decision_id: UUID,
    proposal_id: UUID,
    version_id: UUID,
    version_number: int,
    decision: str,
    next_status: str,
    department_id: UUID,
    owner_user_id: UUID,
    research_work_id: UUID | None,
    actor_user_id: UUID,
    decided_at: datetime,
    correlation_id: UUID,
) -> OutboxMessage:
    """A Department Coordinator decided this exact submitted proposal revision."""
    return OutboxMessage(
        event_type=PROPOSAL_DECIDED,
        event_version=1,
        aggregate_type="research_proposal",
        aggregate_id=proposal_id,
        actor=f"user:{actor_user_id}",
        correlation_id=correlation_id,
        payload={
            "decision_id": str(decision_id),
            "proposal_id": str(proposal_id),
            "version_id": str(version_id),
            "version_number": version_number,
            "decision": decision,
            "next_status": next_status,
            "department_id": str(department_id),
            "owner_user_id": str(owner_user_id),
            "research_work_id": None if research_work_id is None else str(research_work_id),
            "decided_at": decided_at.isoformat(),
        },
    )
