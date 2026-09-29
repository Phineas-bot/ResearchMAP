"""Owner-controlled repository links and cached provider metadata.

Revision ID: 20261002_0011
Revises: 20261001_0010
Create Date: 2026-10-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261002_0011"
down_revision: str | None = "20261001_0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SYNC_STATUSES = (
    "never_synced",
    "healthy",
    "unavailable",
    "authentication_failed",
    "rate_limited",
    "not_found",
)


def upgrade() -> None:
    op.create_table(
        "repository_links",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "research_output_id",
            sa.Uuid(),
            sa.ForeignKey("research_outputs.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("repository_owner", sa.String(100), nullable=False),
        sa.Column("repository_name", sa.String(100), nullable=False),
        sa.Column("repository_url", sa.String(500), nullable=False),
        sa.Column("linked_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("linked_by", "idempotency_key"),
        sa.CheckConstraint("provider = 'github'", name="provider"),
    )
    op.create_table(
        "repository_metadata",
        sa.Column(
            "repository_link_id",
            sa.Uuid(),
            sa.ForeignKey("repository_links.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("provider_repository_id", sa.String(120)),
        sa.Column("canonical_url", sa.String(500)),
        sa.Column("repository_owner", sa.String(100)),
        sa.Column("repository_name", sa.String(100)),
        sa.Column("description", sa.Text()),
        sa.Column("default_branch", sa.String(250)),
        sa.Column("primary_language", sa.String(100)),
        sa.Column("license_spdx", sa.String(100)),
        sa.Column("visibility", sa.String(20)),
        sa.Column("archived", sa.Boolean()),
        sa.Column("provider_updated_at", sa.DateTime(timezone=True)),
        sa.Column("sync_status", sa.String(40), nullable=False),
        sa.Column("provider", sa.String(40)),
        sa.Column("adapter_version", sa.String(100)),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("last_success_at", sa.DateTime(timezone=True)),
        sa.Column("last_error_code", sa.String(100)),
        sa.Column("retry_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(f"sync_status IN {SYNC_STATUSES!r}", name="sync_status"),
        sa.CheckConstraint(
            "visibility IS NULL OR visibility IN ('public', 'private')", name="visibility"
        ),
    )


def downgrade() -> None:
    connection = op.get_bind()
    links = connection.execute(sa.text("SELECT count(*) FROM repository_links")).scalar_one()
    if links:
        raise RuntimeError(f"Refusing to downgrade: {links} repository links would be lost.")
    op.drop_table("repository_metadata")
    op.drop_table("repository_links")
