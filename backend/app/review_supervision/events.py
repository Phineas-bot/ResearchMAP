"""Domain events published by the review and supervision module.

Payloads carry identifiers and outcomes only, never rationale or research content.
"""

from datetime import datetime
from uuid import UUID

from app.system.work import OutboxMessage

PROPOSAL_DECIDED = "review_supervision.proposal_decided"
SUBMISSION_REVIEW_DECIDED = "review_supervision.submission_review_decided"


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


def submission_review_decided(
    *,
    decision_id: UUID,
    review_case_id: UUID,
    research_work_id: UUID,
    submission_version_id: UUID,
    faculty_id: UUID,
    owner_user_id: UUID,
    outcome: str,
    case_status: str,
    actor_user_id: UUID,
    decided_at: datetime,
    correlation_id: UUID,
) -> OutboxMessage:
    """Safe notification-domain fact; it deliberately excludes research content."""
    return OutboxMessage(
        event_type=SUBMISSION_REVIEW_DECIDED,
        event_version=1,
        aggregate_type="submission_review_case",
        aggregate_id=review_case_id,
        actor=f"user:{actor_user_id}",
        correlation_id=correlation_id,
        payload={
            "decision_id": str(decision_id),
            "review_case_id": str(review_case_id),
            "research_work_id": str(research_work_id),
            "submission_version_id": str(submission_version_id),
            "faculty_id": str(faculty_id),
            "owner_user_id": str(owner_user_id),
            "outcome": outcome,
            "case_status": case_status,
            "decided_at": decided_at.isoformat(),
        },
    )
