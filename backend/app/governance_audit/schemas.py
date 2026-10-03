from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class AuditActorView(BaseModel):
    user_id: UUID | None
    display_name: str | None
    role: str | None


class AuditTargetView(BaseModel):
    type: str
    id: UUID | None


class AuditRecordView(BaseModel):
    id: UUID
    actor: AuditActorView
    action: str
    target: AuditTargetView
    occurred_at: datetime
    result: str
    correlation_id: str | None


class AuditRecordPage(BaseModel):
    items: list[AuditRecordView]
    page: int
    page_size: int
    total: int
