from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NotificationView(BaseModel):
    id: UUID
    type: str
    title: str
    summary: str
    action_url: str
    created_at: datetime
    read_at: datetime | None


class NotificationPage(BaseModel):
    items: list[NotificationView]
    page: int
    page_size: int
    total: int
    unread_count: int


class NotificationPreferencesView(BaseModel):
    in_app_enabled: bool = True
    email_available: bool = False
    email_enabled: bool = False


class NotificationPreferencesPatch(StrictModel):
    email_enabled: bool


class ReadAllResult(BaseModel):
    updated: int
