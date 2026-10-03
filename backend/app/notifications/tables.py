from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    UniqueConstraint,
    Uuid,
)

from app.system.database import metadata

notifications = Table(
    "notifications",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("recipient_user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("notification_type", String(100), nullable=False),
    Column("notification_version", Integer, nullable=False),
    Column("title", String(200), nullable=False),
    Column("summary", String(500), nullable=False),
    Column("target_type", String(30), nullable=False),
    Column("target_id", Uuid(), nullable=False),
    Column("action_url", String(500), nullable=False),
    Column("source_event_id", Uuid(), ForeignKey("outbox_events.id"), nullable=False),
    Column("delivery_state", String(20), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("read_at", DateTime(timezone=True)),
    CheckConstraint("notification_version >= 1", name="version"),
    CheckConstraint("delivery_state IN ('available')", name="delivery_state"),
    UniqueConstraint(
        "source_event_id",
        "recipient_user_id",
        "notification_type",
        name="uq_notifications_source_recipient_type",
    ),
    Index(
        "ix_notifications_recipient_unread_created", "recipient_user_id", "read_at", "created_at"
    ),
)


notification_preferences = Table(
    "notification_preferences",
    metadata,
    Column("user_id", Uuid(), ForeignKey("users.id"), primary_key=True),
    Column("email_enabled", Boolean(), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)


notification_deliveries = Table(
    "notification_deliveries",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("notification_id", Uuid(), ForeignKey("notifications.id"), nullable=False),
    Column("channel", String(20), nullable=False),
    Column("status", String(20), nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("last_attempt_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("channel IN ('in_app')", name="channel"),
    CheckConstraint("status IN ('delivered')", name="status"),
    CheckConstraint("attempts >= 1", name="attempts"),
    UniqueConstraint(
        "notification_id",
        "channel",
        name="uq_notification_deliveries_notification_channel",
    ),
)
