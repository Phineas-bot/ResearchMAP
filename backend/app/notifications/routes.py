from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Engine

from app.identity.public import Principal, database_engine, require_principal, utc_now
from app.notifications.schemas import (
    NotificationPage,
    NotificationPreferencesPatch,
    NotificationPreferencesView,
    NotificationView,
    ReadAllResult,
)
from app.notifications.service import (
    email_preference,
    mark_all_read,
    mark_read,
    set_email_preference,
    visible_notifications,
)

router = APIRouter()


@router.get("/notifications", response_model=NotificationPage)
def list_notifications(
    principal: Annotated[Principal, Depends(require_principal)],
    engine: Annotated[Engine, Depends(database_engine)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 50,
    unread_only: bool = False,
) -> NotificationPage:
    now = utc_now()
    with engine.connect() as connection:
        items, total, unread_count = visible_notifications(
            connection,
            principal,
            page=page,
            page_size=page_size,
            unread_only=unread_only,
            now=now,
        )
    return NotificationPage(
        items=items, page=page, page_size=page_size, total=total, unread_count=unread_count
    )


@router.post("/notifications/{notification_id}/read", response_model=NotificationView)
def read_notification(
    notification_id: UUID,
    principal: Annotated[Principal, Depends(require_principal)],
    engine: Annotated[Engine, Depends(database_engine)],
) -> NotificationView:
    with engine.begin() as connection:
        return mark_read(connection, principal, notification_id, now=utc_now())


@router.post("/notifications/read-all", response_model=ReadAllResult)
def read_all_notifications(
    principal: Annotated[Principal, Depends(require_principal)],
    engine: Annotated[Engine, Depends(database_engine)],
) -> ReadAllResult:
    with engine.begin() as connection:
        return ReadAllResult(updated=mark_all_read(connection, principal, now=utc_now()))


@router.get("/notification-preferences", response_model=NotificationPreferencesView)
def get_notification_preferences(
    principal: Annotated[Principal, Depends(require_principal)],
    engine: Annotated[Engine, Depends(database_engine)],
) -> NotificationPreferencesView:
    with engine.connect() as connection:
        enabled = email_preference(connection, principal.user_id)
    return NotificationPreferencesView(email_enabled=enabled)


@router.patch("/notification-preferences", response_model=NotificationPreferencesView)
def update_notification_preferences(
    payload: NotificationPreferencesPatch,
    principal: Annotated[Principal, Depends(require_principal)],
    engine: Annotated[Engine, Depends(database_engine)],
) -> NotificationPreferencesView:
    with engine.begin() as connection:
        enabled = set_email_preference(
            connection, principal.user_id, enabled=payload.email_enabled, now=utc_now()
        )
    return NotificationPreferencesView(email_enabled=enabled)
