from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
)

from app.system.database import metadata

_TIMESTAMP = DateTime(timezone=True)

repository_links = Table(
    "repository_links",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column(
        "research_output_id",
        Uuid(),
        ForeignKey("research_outputs.id"),
        nullable=False,
        unique=True,
    ),
    Column("provider", String(40), nullable=False),
    Column("repository_owner", String(100), nullable=False),
    Column("repository_name", String(100), nullable=False),
    Column("repository_url", String(500), nullable=False),
    Column("linked_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    Column("linked_at", _TIMESTAMP, nullable=False),
    Column("updated_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("linked_by", "idempotency_key"),
    CheckConstraint("provider = 'github'", name="provider"),
)

repository_metadata = Table(
    "repository_metadata",
    metadata,
    Column(
        "repository_link_id",
        Uuid(),
        ForeignKey("repository_links.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("provider_repository_id", String(120)),
    Column("canonical_url", String(500)),
    Column("repository_owner", String(100)),
    Column("repository_name", String(100)),
    Column("description", Text()),
    Column("default_branch", String(250)),
    Column("primary_language", String(100)),
    Column("license_spdx", String(100)),
    Column("visibility", String(20)),
    Column("archived", Boolean()),
    Column("provider_updated_at", _TIMESTAMP),
    Column("sync_status", String(40), nullable=False),
    Column("provider", String(40)),
    Column("adapter_version", String(100)),
    Column("last_attempt_at", _TIMESTAMP),
    Column("last_success_at", _TIMESTAMP),
    Column("last_error_code", String(100)),
    Column("retry_at", _TIMESTAMP),
    CheckConstraint(
        "sync_status IN ('never_synced', 'healthy', 'unavailable', "
        "'authentication_failed', 'rate_limited', 'not_found')",
        name="sync_status",
    ),
    CheckConstraint("visibility IS NULL OR visibility IN ('public', 'private')", name="visibility"),
)
