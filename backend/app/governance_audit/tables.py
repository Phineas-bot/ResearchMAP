from sqlalchemy import JSON, Column, DateTime, Index, String, Table, Uuid
from sqlalchemy.dialects.postgresql import JSONB

from app.system.database import metadata

# Append-only: the migration installs a PostgreSQL trigger that rejects UPDATE and
# DELETE, so recorded evidence cannot be rewritten through the application.
audit_records = Table(
    "audit_records",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("actor_user_id", Uuid(), index=True),
    Column("actor_role", String(50)),
    Column("action", String(100), nullable=False),
    Column("resource_type", String(50), nullable=False),
    Column("resource_id", Uuid(), index=True),
    Column("request_id", String(64)),
    Column("details", JSON().with_variant(JSONB(), "postgresql"), nullable=False),
    Index("ix_audit_records_action_time", "action", "occurred_at"),
    Index("ix_audit_records_request_id", "request_id"),
)
