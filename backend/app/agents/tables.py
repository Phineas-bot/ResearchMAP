from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.system.database import metadata

_TIMESTAMP = DateTime(timezone=True)
_JSON = JSON().with_variant(JSONB(), "postgresql")

# RM-098: decisions an agent prepared. Each runs only when its user confirms that exact
# request in ResearchMAP; until then nothing happens (ADR-016).
agent_actions = Table(
    "agent_actions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("connection_id", Uuid(), ForeignKey("agent_connections.id"), nullable=False),
    Column("user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("tool", String(100), nullable=False),
    Column("method", String(10), nullable=False),
    Column("path", String(500), nullable=False),
    Column("query", _JSON, nullable=False),
    # Secrets such as temporary passwords are removed once the action is no longer pending.
    Column("body", _JSON),
    Column("idempotency_key", String(100), nullable=False),
    Column("status", String(20), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("expires_at", _TIMESTAMP, nullable=False),
    Column("decided_at", _TIMESTAMP),
    # When the current run of a confirmed action began. One still running after
    # RUN_LEASE was interrupted, and its user can run it again (same idempotency key).
    Column("run_started_at", _TIMESTAMP),
    Column("attempts", Integer(), nullable=False, server_default="0"),
    Column("result_status", Integer()),
    Column("result", _JSON),
    CheckConstraint(
        "status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'DECLINED', 'EXPIRED', "
        "'CANCELLED', 'INTERRUPTED')",
        name="status",
    ),
    CheckConstraint("status <> 'RUNNING' OR run_started_at IS NOT NULL", name="running_since"),
    Index("ix_agent_actions_user_status", "user_id", "status"),
)
