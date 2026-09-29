from datetime import datetime
from uuid import UUID

from app.system.work import OutboxMessage

RESEARCH_OUTPUT_CREATED = "documents_submissions.research_output_created"


def research_output_created(
    *,
    output_id: UUID,
    research_work_id: UUID,
    output_type: str,
    department_id: UUID,
    owner_user_id: UUID,
    actor_user_id: UUID,
    created_at: datetime,
    correlation_id: UUID,
) -> OutboxMessage:
    """A participant recorded an output of a ResearchWork. Titles stay out of events."""
    return OutboxMessage(
        event_type=RESEARCH_OUTPUT_CREATED,
        event_version=1,
        aggregate_type="research_output",
        aggregate_id=output_id,
        actor=f"user:{actor_user_id}",
        correlation_id=correlation_id,
        payload={
            "research_output_id": str(output_id),
            "research_work_id": str(research_work_id),
            "output_type": output_type,
            "department_id": str(department_id),
            "owner_user_id": str(owner_user_id),
            "created_at": created_at.isoformat(),
        },
    )
