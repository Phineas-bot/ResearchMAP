"""Self-service password reset links (RM-104).

Adds ``password_reset_tokens``: one row per emailed link, holding only the token's SHA-256
hash, with when it was issued, when it expires, and when it was used or cancelled.

The downgrade drops the table. Outstanding links stop working, which is safe: anyone can
ask for a new one once the feature is back.

Revision ID: 20261026_0035
Revises: 20261025_0034
"""

import sqlalchemy as sa
from alembic import op

revision = "20261026_0035"
down_revision = "20261025_0034"
branch_labels = None
depends_on = None

_TIMESTAMP = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "password_reset_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.Column("expires_at", _TIMESTAMP, nullable=False),
        sa.Column("used_at", _TIMESTAMP),
        sa.Column("cancelled_at", _TIMESTAMP),
        sa.CheckConstraint(
            "expires_at > created_at", name=op.f("ck_password_reset_tokens_lifetime")
        ),
        sa.CheckConstraint(
            "used_at IS NULL OR cancelled_at IS NULL",
            name=op.f("ck_password_reset_tokens_used_or_cancelled"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_password_reset_tokens_user_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_password_reset_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_password_reset_tokens_token_hash")),
    )
    op.create_index(
        "ix_password_reset_tokens_user_created",
        "password_reset_tokens",
        ["user_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_password_reset_tokens_user_created", table_name="password_reset_tokens")
    op.drop_table("password_reset_tokens")
