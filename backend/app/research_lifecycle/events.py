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
