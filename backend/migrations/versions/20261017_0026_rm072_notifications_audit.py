"""Role-aware notifications and searchable audit indexes (RM-072).

Revision ID: 20261017_0026
Revises: 20261016_0025
"""

import os

import sqlalchemy as sa
from alembic import op

revision = "20261017_0026"
down_revision = "20261016_0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notifications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("recipient_user_id", sa.Uuid(), nullable=False),
        sa.Column("notification_type", sa.String(100), nullable=False),
        sa.Column("notification_version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("summary", sa.String(500), nullable=False),
        sa.Column("target_type", sa.String(30), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("action_url", sa.String(500), nullable=False),
        sa.Column("source_event_id", sa.Uuid(), nullable=False),
        sa.Column("delivery_state", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("notification_version >= 1", name=op.f("ck_notifications_version")),
        sa.CheckConstraint(
            "delivery_state IN ('available')", name=op.f("ck_notifications_delivery_state")
        ),
        sa.ForeignKeyConstraint(
            ["recipient_user_id"],
            ["users.id"],
            name=op.f("fk_notifications_recipient_user_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["source_event_id"],
            ["outbox_events.id"],
            name=op.f("fk_notifications_source_event_id_outbox_events"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notifications")),
        sa.UniqueConstraint(
            "source_event_id",
            "recipient_user_id",
            "notification_type",
            name=op.f("uq_notifications_source_recipient_type"),
        ),
    )
    op.create_index(
        "ix_notifications_recipient_unread_created",
        "notifications",
        ["recipient_user_id", "read_at", "created_at"],
    )
    op.create_table(
        "notification_preferences",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("email_enabled", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_notification_preferences_user_id_users")
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_notification_preferences")),
    )
    op.create_table(
        "notification_deliveries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("notification_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "channel IN ('in_app')", name=op.f("ck_notification_deliveries_channel")
        ),
        sa.CheckConstraint(
            "status IN ('delivered')", name=op.f("ck_notification_deliveries_status")
        ),
        sa.CheckConstraint("attempts >= 1", name=op.f("ck_notification_deliveries_attempts")),
        sa.ForeignKeyConstraint(
            ["notification_id"],
            ["notifications.id"],
            name=op.f("fk_notification_deliveries_notification_id_notifications"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_deliveries")),
        sa.UniqueConstraint(
            "notification_id",
            "channel",
            name=op.f("uq_notification_deliveries_notification_channel"),
        ),
    )
    op.create_index("ix_audit_records_action_time", "audit_records", ["action", "occurred_at"])
    op.create_index("ix_audit_records_request_id", "audit_records", ["request_id"])


def downgrade() -> None:
    if os.getenv("RESEARCHMAP_ENV", "development") not in {"development", "test"}:
        raise RuntimeError("RM-072 notification removal is forbidden in production")
    connection = op.get_bind()
    for table in ("notification_deliveries", "notification_preferences", "notifications"):
        if connection.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar_one():
            raise RuntimeError("RM-072 schema removal requires an empty development/test database")
    op.drop_index("ix_audit_records_request_id", table_name="audit_records")
    op.drop_index("ix_audit_records_action_time", table_name="audit_records")
    op.drop_table("notification_deliveries")
    op.drop_table("notification_preferences")
    op.drop_index("ix_notifications_recipient_unread_created", table_name="notifications")
    op.drop_table("notifications")
