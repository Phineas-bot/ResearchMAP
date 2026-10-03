"""Public notification subscriber contract for the durable-work dispatcher."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import cast
from uuid import UUID, uuid4

from sqlalchemy import Connection, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.identity.public import role_holders
from app.notifications.tables import notification_deliveries, notifications
from app.research_lifecycle.public import work_scope
from app.system.work import OutboxEvent, OutboxHandler, outbox_events


@dataclass(frozen=True, slots=True)
class NotificationDraft:
    notification_type: str
    title: str
    summary: str
    target_type: str
    target_id: UUID
    action_url: str
    recipient_ids: tuple[UUID, ...]


def _uuid(payload: Mapping[str, object], key: str) -> UUID:
    return UUID(str(payload[key]))


def _explicit_recipients(payload: Mapping[str, object]) -> tuple[UUID, ...]:
    values = payload.get("notify_user_ids", ())
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
        return ()
    return tuple(UUID(str(value)) for value in cast(Sequence[object], values))


def _owner_draft(
    event: OutboxEvent,
    *,
    notification_type: str,
    title: str,
    summary: str,
    action_url: str,
) -> NotificationDraft:
    work_id = _uuid(event.payload, "research_work_id")
    return NotificationDraft(
        notification_type,
        title,
        summary,
        "research_work",
        work_id,
        action_url.format(research_work_id=work_id),
        (_uuid(event.payload, "owner_user_id"),),
    )


def _proposal_submitted(
    connection: Connection, event: OutboxEvent, now: datetime
) -> NotificationDraft:
    department_id = _uuid(event.payload, "department_id")
    recipients = tuple(
        row.user_id
        for row in connection.execute(role_holders("department_coordinator", now=now))
        if row.department_id == department_id
    )
    proposal_id = _uuid(event.payload, "proposal_id")
    return NotificationDraft(
        "proposal_submitted",
        "Proposal ready for review",
        "A submitted proposal in your department is ready for review.",
        "research_proposal",
        proposal_id,
        f"/review-queue/{proposal_id}",
        recipients,
    )


def _proposal_decided(event: OutboxEvent) -> NotificationDraft:
    proposal_id = _uuid(event.payload, "proposal_id")
    decision = str(event.payload["decision"]).lower()
    return NotificationDraft(
        "proposal_decided",
        "Proposal decision recorded",
        f"Your submitted proposal was {decision.replace('_', ' ')}.",
        "research_proposal",
        proposal_id,
        f"/proposals/{proposal_id}",
        (_uuid(event.payload, "owner_user_id"),),
    )


def _team_draft(event: OutboxEvent) -> NotificationDraft:
    work_id = _uuid(event.payload, "research_work_id")
    changed_user = _uuid(event.payload, "user_id")
    owner = _uuid(event.payload, "owner_user_id")
    ended = event.event_type.endswith("_ended")
    role = str(event.payload.get("role") or event.payload.get("contribution_role") or "team")
    return NotificationDraft(
        event.event_type.rsplit(".", 1)[-1],
        "Research team changed",
        f"Your {role.replace('_', ' ')} relationship was {'ended' if ended else 'recorded'}.",
        "research_work",
        work_id,
        f"/research-works/{work_id}",
        tuple(dict.fromkeys((changed_user, owner))),
    )


def _collaboration_draft(event: OutboxEvent) -> NotificationDraft:
    request_id = _uuid(event.payload, "collaboration_request_id")
    action = str(event.payload.get("action", "UPDATED")).lower().replace("_", " ")
    return NotificationDraft(
        event.event_type.rsplit(".", 1)[-1],
        "Collaboration request updated",
        f"A collaboration request was {action}.",
        "collaboration_request",
        request_id,
        f"/collaboration?request={request_id}",
        _explicit_recipients(event.payload),
    )


def _recognition_draft(event: OutboxEvent) -> NotificationDraft:
    work_id = _uuid(event.payload, "research_work_id")
    granted = event.event_type.endswith("recognition_granted")
    return NotificationDraft(
        event.event_type.rsplit(".", 1)[-1],
        "Research recognition updated",
        f"Recognition for your research was {'granted' if granted else 'revoked'}.",
        "research_work",
        work_id,
        f"/research-works/{work_id}",
        _explicit_recipients(event.payload),
    )


def _publication_requested(
    connection: Connection, event: OutboxEvent, now: datetime
) -> NotificationDraft | None:
    work_id = _uuid(event.payload, "research_work_id")
    scope = work_scope(connection, work_id)
    if scope is None:
        return None
    recipients = tuple(
        row.user_id
        for row in connection.execute(role_holders("faculty_administrator", now=now))
        if row.faculty_id == scope.faculty_id
    )
    request_id = _uuid(event.payload, "publication_request_id")
    return NotificationDraft(
        "publication_requested",
        "Publication request ready for review",
        "A publication request in your faculty is ready for review.",
        "research_work",
        work_id,
        f"/publication-requests/{request_id}",
        recipients,
    )


def _publication_decided(event: OutboxEvent) -> NotificationDraft:
    work_id = _uuid(event.payload, "research_work_id")
    outcome = str(event.payload["outcome"]).lower()
    return NotificationDraft(
        "publication_decided",
        "Publication decision recorded",
        f"Your publication request was {outcome}.",
        "research_work",
        work_id,
        f"/research-works/{work_id}",
        (_uuid(event.payload, "requested_by"),),
    )


def _draft(connection: Connection, event: OutboxEvent, now: datetime) -> NotificationDraft | None:
    if event.event_type == "research_lifecycle.proposal_submitted":
        return _proposal_submitted(connection, event, now)
    if event.event_type == "review_supervision.proposal_decided":
        return _proposal_decided(event)
    if event.event_type == "research_lifecycle.workflow_transitioned":
        return _owner_draft(
            event,
            notification_type="workflow_transitioned",
            title="Research workflow updated",
            summary="Your research moved to its next recorded workflow stage.",
            action_url="/research-works/{research_work_id}",
        )
    if event.event_type == "review_supervision.submission_review_decided":
        return _owner_draft(
            event,
            notification_type="submission_review_decided",
            title="Submission review recorded",
            summary="A review decision was recorded for your research submission.",
            action_url="/research-works/{research_work_id}",
        )
    if event.event_type.startswith("research_lifecycle.") and event.event_type.rsplit(".", 1)[
        -1
    ] in {
        "supervisor_assigned",
        "examiner_assigned",
        "assignment_ended",
        "participant_added",
        "participant_ended",
    }:
        return _team_draft(event)
    if event.event_type.startswith("collaboration_recognition.collaboration_"):
        return _collaboration_draft(event)
    if event.event_type in {
        "collaboration_recognition.recognition_granted",
        "collaboration_recognition.recognition_revoked",
    }:
        return _recognition_draft(event)
    if event.event_type == "PUBLICATION_REQUESTED":
        return _publication_requested(connection, event, now)
    if event.event_type in {"PUBLICATION_APPROVED", "PUBLICATION_REJECTED"}:
        return _publication_decided(event)
    return None


def create_notifications(connection: Connection, event: OutboxEvent) -> None:
    occurred_at = connection.execute(
        select(outbox_events.c.occurred_at).where(outbox_events.c.id == event.id)
    ).scalar_one()
    draft = _draft(connection, event, occurred_at)
    if draft is None:
        return
    for recipient_id in dict.fromkeys(draft.recipient_ids):
        notification_id = connection.execute(
            postgres_insert(notifications)
            .values(
                id=uuid4(),
                recipient_user_id=recipient_id,
                notification_type=draft.notification_type,
                notification_version=1,
                title=draft.title,
                summary=draft.summary,
                target_type=draft.target_type,
                target_id=draft.target_id,
                action_url=draft.action_url,
                source_event_id=event.id,
                delivery_state="available",
                created_at=occurred_at,
                read_at=None,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    notifications.c.source_event_id,
                    notifications.c.recipient_user_id,
                    notifications.c.notification_type,
                ]
            )
            .returning(notifications.c.id)
        ).scalar_one_or_none()
        if notification_id is not None:
            connection.execute(
                notification_deliveries.insert().values(
                    id=uuid4(),
                    notification_id=notification_id,
                    channel="in_app",
                    status="delivered",
                    attempts=1,
                    last_attempt_at=occurred_at,
                )
            )


SUPPORTED_EVENTS = (
    "research_lifecycle.proposal_submitted",
    "review_supervision.proposal_decided",
    "research_lifecycle.workflow_transitioned",
    "review_supervision.submission_review_decided",
    "research_lifecycle.supervisor_assigned",
    "research_lifecycle.examiner_assigned",
    "research_lifecycle.assignment_ended",
    "research_lifecycle.participant_added",
    "research_lifecycle.participant_ended",
    "collaboration_recognition.collaboration_requested",
    "collaboration_recognition.collaboration_request_revised",
    "collaboration_recognition.collaboration_decided",
    "collaboration_recognition.collaboration_withdrawn",
    "collaboration_recognition.recognition_granted",
    "collaboration_recognition.recognition_revoked",
    "PUBLICATION_REQUESTED",
    "PUBLICATION_APPROVED",
    "PUBLICATION_REJECTED",
)


def notification_outbox_handlers() -> dict[str, OutboxHandler]:
    return {event_type: create_notifications for event_type in SUPPORTED_EVENTS}
