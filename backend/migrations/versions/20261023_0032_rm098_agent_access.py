"""User-directed agent access through MCP (RM-098, ADR-016).

Adds the OAuth records for agents (clients, consents, codes, connections, tokens), the
decisions agents prepare for their users to confirm, and the "via agent" mark on audit
records. Every secret is stored as a SHA-256 hash.

The downgrade refuses while any agent connection exists: dropping the tables would erase
who connected what, and the audit records would lose their "via agent" mark.

Revision ID: 20261023_0032
Revises: 20261022_0031
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261023_0032"
down_revision = "20261022_0031"
branch_labels = None
depends_on = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
_TIMESTAMP = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "agent_clients",
        sa.Column("client_id", sa.String(64), nullable=False),
        sa.Column("client_name", sa.String(200)),
        sa.Column("redirect_uris", _JSON, nullable=False),
        sa.Column("registration", _JSON, nullable=False),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.PrimaryKeyConstraint("client_id", name=op.f("pk_agent_clients")),
    )
    op.create_table(
        "agent_authorization_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("client_id", sa.String(64), nullable=False),
        sa.Column("redirect_uri", sa.String(2000), nullable=False),
        sa.Column("redirect_uri_provided_explicitly", sa.Boolean(), nullable=False),
        sa.Column("code_challenge", sa.String(128), nullable=False),
        sa.Column("scopes", _JSON, nullable=False),
        sa.Column("resource", sa.String(2000)),
        sa.Column("state", sa.String(2000)),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.Column("expires_at", _TIMESTAMP, nullable=False),
        sa.Column("completed_at", _TIMESTAMP),
        sa.ForeignKeyConstraint(
            ["client_id"],
            ["agent_clients.client_id"],
            name=op.f("fk_agent_authorization_requests_client_id_agent_clients"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_authorization_requests")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_agent_authorization_requests_token_hash")),
    )
    op.create_table(
        "agent_connections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role_assignment_id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.String(64), nullable=False),
        sa.Column("scopes", _JSON, nullable=False),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.Column("last_used_at", _TIMESTAMP),
        sa.Column("revoked_at", _TIMESTAMP),
        sa.Column("revoked_reason", sa.String(40)),
        sa.CheckConstraint(
            "(revoked_at IS NULL) = (revoked_reason IS NULL)",
            name=op.f("ck_agent_connections_revocation_reason"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_agent_connections_user_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["role_assignment_id"],
            ["user_roles.id"],
            name=op.f("fk_agent_connections_role_assignment_id_user_roles"),
        ),
        sa.ForeignKeyConstraint(
            ["client_id"],
            ["agent_clients.client_id"],
            name=op.f("fk_agent_connections_client_id_agent_clients"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_connections")),
    )
    op.create_index(
        op.f("ix_agent_connections_user_id"), "agent_connections", ["user_id"], unique=False
    )
    op.create_table(
        "agent_authorization_codes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("client_id", sa.String(64), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role_assignment_id", sa.Uuid(), nullable=False),
        sa.Column("scopes", _JSON, nullable=False),
        sa.Column("code_challenge", sa.String(128), nullable=False),
        sa.Column("redirect_uri", sa.String(2000), nullable=False),
        sa.Column("redirect_uri_provided_explicitly", sa.Boolean(), nullable=False),
        sa.Column("resource", sa.String(2000)),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.Column("expires_at", _TIMESTAMP, nullable=False),
        sa.Column("used_at", _TIMESTAMP),
        sa.Column("connection_id", sa.Uuid()),
        sa.ForeignKeyConstraint(
            ["client_id"],
            ["agent_clients.client_id"],
            name=op.f("fk_agent_authorization_codes_client_id_agent_clients"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_agent_authorization_codes_user_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["role_assignment_id"],
            ["user_roles.id"],
            name=op.f("fk_agent_authorization_codes_role_assignment_id_user_roles"),
        ),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["agent_connections.id"],
            name=op.f("fk_agent_authorization_codes_connection_id_agent_connections"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_authorization_codes")),
        sa.UniqueConstraint("code_hash", name=op.f("uq_agent_authorization_codes_code_hash")),
    )
    op.create_table(
        "agent_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("scopes", _JSON, nullable=False),
        sa.Column("resource", sa.String(2000)),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.Column("expires_at", _TIMESTAMP, nullable=False),
        sa.Column("rotated_at", _TIMESTAMP),
        sa.CheckConstraint("kind IN ('access', 'refresh')", name=op.f("ck_agent_tokens_kind")),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["agent_connections.id"],
            name=op.f("fk_agent_tokens_connection_id_agent_connections"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_agent_tokens_token_hash")),
    )
    op.create_index(
        op.f("ix_agent_tokens_connection_id"), "agent_tokens", ["connection_id"], unique=False
    )
    op.create_table(
        "agent_actions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("tool", sa.String(100), nullable=False),
        sa.Column("method", sa.String(10), nullable=False),
        sa.Column("path", sa.String(500), nullable=False),
        sa.Column("query", _JSON, nullable=False),
        sa.Column("body", _JSON),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.Column("expires_at", _TIMESTAMP, nullable=False),
        sa.Column("decided_at", _TIMESTAMP),
        sa.Column("run_started_at", _TIMESTAMP),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("result_status", sa.Integer()),
        sa.Column("result", _JSON),
        sa.CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'DECLINED', 'EXPIRED', "
            "'CANCELLED', 'INTERRUPTED')",
            name=op.f("ck_agent_actions_status"),
        ),
        sa.CheckConstraint(
            "status <> 'RUNNING' OR run_started_at IS NOT NULL",
            name=op.f("ck_agent_actions_running_since"),
        ),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["agent_connections.id"],
            name=op.f("fk_agent_actions_connection_id_agent_connections"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_agent_actions_user_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_actions")),
    )
    op.create_index(
        "ix_agent_actions_user_status", "agent_actions", ["user_id", "status"], unique=False
    )
    with op.batch_alter_table("audit_records") as batch:
        batch.add_column(sa.Column("agent_connection_id", sa.Uuid()))
    op.create_index(
        "ix_audit_records_agent_connection_id",
        "audit_records",
        ["agent_connection_id"],
        unique=False,
    )


def downgrade() -> None:
    connected = op.get_bind().execute(sa.text("SELECT count(*) FROM agent_connections")).scalar()
    if connected:
        raise RuntimeError(
            "agent_connections holds connections; the downgrade would erase who connected "
            "which agent. Revoke and remove them deliberately first."
        )
    op.drop_index("ix_audit_records_agent_connection_id", table_name="audit_records")
    with op.batch_alter_table("audit_records") as batch:
        batch.drop_column("agent_connection_id")
    op.drop_index("ix_agent_actions_user_status", table_name="agent_actions")
    op.drop_table("agent_actions")
    op.drop_index(op.f("ix_agent_tokens_connection_id"), table_name="agent_tokens")
    op.drop_table("agent_tokens")
    op.drop_table("agent_authorization_codes")
    op.drop_index(op.f("ix_agent_connections_user_id"), table_name="agent_connections")
    op.drop_table("agent_connections")
    op.drop_table("agent_authorization_requests")
    op.drop_table("agent_clients")
