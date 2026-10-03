from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, RowMapping, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.collaboration_recognition.public import collaboration_request_visible
from app.identity.public import Principal
from app.notifications.schemas import NotificationView
from app.notifications.tables import notification_preferences, notifications
from app.research_lifecycle.public import proposal_access, work_access
from app.system.problems import ApplicationProblem


def _visible(
    connection: Connection, principal: Principal, row: RowMapping, *, now: datetime
) -> bool:
    if row["target_type"] == "research_proposal":
        return row["target_id"] in proposal_access(connection, principal, [row["target_id"]])
    if row["target_type"] == "research_work":
        return work_access(connection, principal, row["target_id"], now=now) is not None
    if row["target_type"] == "collaboration_request":
        return collaboration_request_visible(connection, principal, row["target_id"])
    return False


def _view(row: RowMapping) -> NotificationView:
    return NotificationView(
        id=row["id"],
        type=row["notification_type"],
        title=row["title"],
        summary=row["summary"],
        action_url=row["action_url"],
        created_at=row["created_at"],
        read_at=row["read_at"],
    )


def visible_notifications(
    connection: Connection,
    principal: Principal,
    *,
    page: int,
    page_size: int,
    unread_only: bool,
    now: datetime,
) -> tuple[list[NotificationView], int, int]:
    rows = list(
        connection.execute(
            select(notifications)
            .where(notifications.c.recipient_user_id == principal.user_id)
            .order_by(notifications.c.created_at.desc(), notifications.c.id.desc())
        ).mappings()
    )
    visible = [row for row in rows if _visible(connection, principal, row, now=now)]
    unread_count = sum(row["read_at"] is None for row in visible)
    filtered = [row for row in visible if not unread_only or row["read_at"] is None]
    start = (page - 1) * page_size
    return [_view(row) for row in filtered[start : start + page_size]], len(filtered), unread_count


def mark_read(
    connection: Connection,
    principal: Principal,
    notification_id: UUID,
    *,
    now: datetime,
) -> NotificationView:
    row = (
        connection.execute(
            select(notifications).where(
                notifications.c.id == notification_id,
                notifications.c.recipient_user_id == principal.user_id,
            )
        )
        .mappings()
        .first()
    )
    if row is None or not _visible(connection, principal, row, now=now):
        raise ApplicationProblem(404, "not_found", "Resource not found.")
    view = _view(row)
    if row["read_at"] is None:
        connection.execute(
            update(notifications).where(notifications.c.id == notification_id).values(read_at=now)
        )
        return view.model_copy(update={"read_at": now})
    return view


def mark_all_read(connection: Connection, principal: Principal, *, now: datetime) -> int:
    rows = list(
        connection.execute(
            select(notifications).where(
                notifications.c.recipient_user_id == principal.user_id,
                notifications.c.read_at.is_(None),
            )
        ).mappings()
    )
    ids = [row["id"] for row in rows if _visible(connection, principal, row, now=now)]
    if not ids:
        return 0
    connection.execute(update(notifications).where(notifications.c.id.in_(ids)).values(read_at=now))
    return len(ids)


def email_preference(connection: Connection, user_id: UUID) -> bool:
    return bool(
        connection.execute(
            select(notification_preferences.c.email_enabled).where(
                notification_preferences.c.user_id == user_id
            )
        ).scalar_one_or_none()
    )


def set_email_preference(
    connection: Connection, user_id: UUID, *, enabled: bool, now: datetime
) -> bool:
    if enabled:
        raise ApplicationProblem(
            409,
            "notification_channel_unavailable",
            "Email notifications are not enabled by institutional policy.",
        )
    connection.execute(
        postgres_insert(notification_preferences)
        .values(user_id=user_id, email_enabled=False, updated_at=now)
        .on_conflict_do_update(
            index_elements=[notification_preferences.c.user_id],
            set_={"email_enabled": False, "updated_at": now},
        )
    )
    return False
