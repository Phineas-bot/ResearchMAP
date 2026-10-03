from datetime import datetime
from uuid import UUID

from app.system.work import OutboxMessage

PUBLICATION_REQUESTED = "PUBLICATION_REQUESTED"
PUBLICATION_APPROVED = "PUBLICATION_APPROVED"
PUBLICATION_REJECTED = "PUBLICATION_REJECTED"


def publication_requested(
    request_id: UUID,
    *,
    output_id: UUID,
    work_id: UUID,
    requested_by: UUID,
    actor: str,
    correlation_id: UUID,
) -> OutboxMessage:
    return OutboxMessage(
        event_type=PUBLICATION_REQUESTED,
        aggregate_type="PublicationRequest",
        aggregate_id=request_id,
        actor=actor,
        correlation_id=correlation_id,
        payload={
            "publication_request_id": str(request_id),
            "research_output_id": str(output_id),
            "research_work_id": str(work_id),
            "requested_by": str(requested_by),
        },
    )


def publication_decided(
    request_id: UUID,
    *,
    decision_id: UUID,
    record_id: UUID | None,
    outcome: str,
    work_id: UUID,
    requested_by: UUID,
    occurred_at: datetime,
    actor: str,
    correlation_id: UUID,
) -> OutboxMessage:
    del occurred_at
    event_type = PUBLICATION_APPROVED if outcome == "APPROVED" else PUBLICATION_REJECTED
    payload = {
        "publication_request_id": str(request_id),
        "publication_decision_id": str(decision_id),
        "outcome": outcome,
        "research_work_id": str(work_id),
        "requested_by": str(requested_by),
    }
    if record_id is not None:
        payload["publication_record_id"] = str(record_id)
    return OutboxMessage(
        event_type=event_type,
        aggregate_type="PublicationRecord" if record_id is not None else "PublicationRequest",
        aggregate_id=record_id or request_id,
        actor=actor,
        correlation_id=correlation_id,
        payload=payload,
    )


PUBLICATION_WITHDRAWN = "PUBLICATION_WITHDRAWN"
PUBLICATION_EMBARGO_RELEASED = "PUBLICATION_EMBARGO_RELEASED"


def publication_record_changed(
    record_id: UUID,
    *,
    event_type: str,
    actor: str,
    correlation_id: UUID,
    fact_id: UUID,
) -> OutboxMessage:
    """Withdrawal or embargo release (RM-071). Identifiers only: never the rationale."""
    return OutboxMessage(
        event_type=event_type,
        aggregate_type="PublicationRecord",
        aggregate_id=record_id,
        actor=actor,
        correlation_id=correlation_id,
        payload={"publication_record_id": str(record_id), "fact_id": str(fact_id)},
    )
