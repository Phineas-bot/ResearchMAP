"""Domain events published by collaboration requests and recognition (RM-061).

Each event is appended in the transaction of the change it records, and only when that
change is new, so a retried command never publishes twice. Payloads carry identifiers,
codes and times only: never request text, clarification questions, decision or
revocation reasons, or recognition evidence. ``transition_id`` (or the recognition and
its action) identifies the fact, so a consumer can remove duplicate deliveries.

``notify_user_ids`` names who the event concerns: the other party of a request, or a
recognized work's lead researcher. The notifications module (RM-072) still checks
current access before showing anything.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from app.system.work import OutboxMessage

COLLABORATION_REQUESTED = "collaboration_recognition.collaboration_requested"
COLLABORATION_REQUEST_REVISED = "collaboration_recognition.collaboration_request_revised"
COLLABORATION_DECIDED = "collaboration_recognition.collaboration_decided"
COLLABORATION_WITHDRAWN = "collaboration_recognition.collaboration_withdrawn"
RECOGNITION_GRANTED = "collaboration_recognition.recognition_granted"
RECOGNITION_REVOKED = "collaboration_recognition.recognition_revoked"

EVENT_FOR_ACTION: dict[str, str] = {
    "REQUESTED": COLLABORATION_REQUESTED,
    "REVISED": COLLABORATION_REQUEST_REVISED,
    "CLARIFICATION_REQUESTED": COLLABORATION_DECIDED,
    "ACCEPTED": COLLABORATION_DECIDED,
    "DECLINED": COLLABORATION_DECIDED,
    "WITHDRAWN": COLLABORATION_WITHDRAWN,
}


def collaboration_event(
    *,
    request_id: UUID,
    transition_id: UUID,
    sequence: int,
    action: str,
    status: str,
    kind: str,
    research_work_id: UUID,
    research_output_id: UUID | None,
    department_id: UUID,
    requester_user_id: UUID,
    recipient_user_id: UUID,
    revision_number: int,
    notify_user_ids: Sequence[UUID],
    actor: str,
    correlation_id: UUID,
    occurred_at: datetime,
) -> OutboxMessage:
    payload: dict[str, Any] = {
        "collaboration_request_id": str(request_id),
        "transition_id": str(transition_id),
        "sequence": sequence,
        "action": action,
        "status": status,
        "kind": kind,
        "research_work_id": str(research_work_id),
        "research_output_id": None if research_output_id is None else str(research_output_id),
        "department_id": str(department_id),
        "requester_user_id": str(requester_user_id),
        "recipient_user_id": str(recipient_user_id),
        "revision_number": revision_number,
        "notify_user_ids": [str(user_id) for user_id in notify_user_ids],
        "occurred_at": occurred_at.isoformat(),
    }
    return OutboxMessage(
        event_type=EVENT_FOR_ACTION[action],
        aggregate_type="collaboration_request",
        aggregate_id=request_id,
        actor=actor,
        correlation_id=correlation_id,
        payload=payload,
    )


def recognition_event(
    event_type: str,
    *,
    recognition_id: UUID,
    research_work_id: UUID,
    research_output_id: UUID | None,
    category: str,
    department_id: UUID,
    owner_user_id: UUID,
    verifier_user_id: UUID,
    actor: str,
    correlation_id: UUID,
    occurred_at: datetime,
) -> OutboxMessage:
    payload: dict[str, Any] = {
        "recognition_id": str(recognition_id),
        "research_work_id": str(research_work_id),
        "research_output_id": None if research_output_id is None else str(research_output_id),
        "category": category,
        "department_id": str(department_id),
        "owner_user_id": str(owner_user_id),
        "verifier_user_id": str(verifier_user_id),
        "notify_user_ids": [str(owner_user_id)],
        "occurred_at": occurred_at.isoformat(),
    }
    return OutboxMessage(
        event_type=event_type,
        aggregate_type="recognition",
        aggregate_id=recognition_id,
        actor=actor,
        correlation_id=correlation_id,
        payload=payload,
    )
