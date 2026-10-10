from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.system.database import metadata

_TIMESTAMP = DateTime(timezone=True)
_JSON = JSON().with_variant(JSONB(), "postgresql")

users = Table(
    "users",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("email", String(320), nullable=False, unique=True),
    Column("display_name", String(200), nullable=False),
    Column("status", String(20), nullable=False),
    Column("password_hash", String(255)),
    Column("password_change_required", Boolean(), nullable=False),
    Column("failed_sign_in_count", Integer(), nullable=False),
    Column("locked_until", _TIMESTAMP),
    Column("last_sign_in_at", _TIMESTAMP),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("updated_at", _TIMESTAMP, nullable=False),
    # RM-094: the role a new session starts in, when it is still valid.
    Column(
        "last_active_role_assignment_id",
        Uuid(),
        ForeignKey("user_roles.id", use_alter=True),
    ),
    CheckConstraint("status IN ('active', 'inactive')", name="status"),
    CheckConstraint("email = lower(email)", name="email_normalized"),
    CheckConstraint("failed_sign_in_count >= 0", name="failed_sign_in_count"),
)

roles = Table(
    "roles",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("code", String(50), nullable=False, unique=True),
    Column("name", String(100), nullable=False),
    Column("scope_level", String(20), nullable=False),
    CheckConstraint("scope_level IN ('institution', 'faculty', 'department')", name="scope_level"),
)

user_roles = Table(
    "user_roles",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("user_id", Uuid(), ForeignKey("users.id"), nullable=False, index=True),
    Column("role_id", Uuid(), ForeignKey("roles.id"), nullable=False),
    Column("faculty_id", Uuid(), ForeignKey("faculties.id")),
    Column("department_id", Uuid(), ForeignKey("departments.id")),
    Column("starts_at", _TIMESTAMP, nullable=False),
    Column("ends_at", _TIMESTAMP),
    Column("granted_by", Uuid(), ForeignKey("users.id")),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("revoked_at", _TIMESTAMP),
    Column("revoked_by", Uuid(), ForeignKey("users.id")),
    CheckConstraint("faculty_id IS NULL OR department_id IS NULL", name="single_scope"),
    CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="effective_range"),
    Index(
        "uq_user_roles_active_assignment",
        "user_id",
        "role_id",
        "faculty_id",
        "department_id",
        unique=True,
        postgresql_where=text("revoked_at IS NULL"),
        postgresql_nulls_not_distinct=True,
    ),
)

researcher_profiles = Table(
    "researcher_profiles",
    metadata,
    Column("user_id", Uuid(), ForeignKey("users.id"), primary_key=True),
    Column("institutional_identifier", String(100), unique=True),
    Column("department_id", Uuid(), ForeignKey("departments.id"), nullable=False, index=True),
    Column("researcher_type", String(30), nullable=False),
    Column("orcid", String(19)),
    Column("profile_visibility", String(20), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("updated_at", _TIMESTAMP, nullable=False),
    CheckConstraint(
        "researcher_type IN ('bsc_student', 'masters_student', 'faculty_researcher')",
        name="researcher_type",
    ),
    CheckConstraint("profile_visibility IN ('internal', 'restricted')", name="visibility"),
)

auth_sessions = Table(
    "auth_sessions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("user_id", Uuid(), ForeignKey("users.id"), nullable=False, index=True),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("csrf_token", String(64), nullable=False),
    Column("active_role_assignment_id", Uuid(), ForeignKey("user_roles.id")),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("last_seen_at", _TIMESTAMP, nullable=False),
    Column("idle_expires_at", _TIMESTAMP, nullable=False),
    Column("absolute_expires_at", _TIMESTAMP, nullable=False),
    Column("revoked_at", _TIMESTAMP),
)

# RM-094: university-email sign-in. One row per address: the personal code is kept as a
# hash, and an address with no account yet holds its code until the first sign-in.
email_sign_in_codes = Table(
    "email_sign_in_codes",
    metadata,
    Column("email", String(320), primary_key=True),
    Column("user_id", Uuid(), ForeignKey("users.id"), unique=True),
    Column("code_hash", String(255)),
    Column("issued_at", _TIMESTAMP),
    Column("last_sent_at", _TIMESTAMP, nullable=False),
    Column("failed_attempts", Integer(), nullable=False),
    Column("locked_until", _TIMESTAMP),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("updated_at", _TIMESTAMP, nullable=False),
    CheckConstraint("email = lower(email)", name="email_normalized"),
    CheckConstraint("failed_attempts >= 0", name="failed_attempts"),
    CheckConstraint("(code_hash IS NULL) = (issued_at IS NULL)", name="code_issued"),
)

# RM-098: agents a user connects through the MCP server (ADR-016). ResearchMAP is the OAuth
# authorization server. Every secret (consent links, authorization codes, access and
# refresh tokens) is stored only as a SHA-256 hash.
agent_clients = Table(
    "agent_clients",
    metadata,
    Column("client_id", String(64), primary_key=True),
    Column("client_name", String(200)),
    Column("redirect_uris", _JSON, nullable=False),
    # The public registration record. Clients are public (PKCE, no secret).
    Column("registration", _JSON, nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
)

agent_authorization_requests = Table(
    "agent_authorization_requests",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("client_id", String(64), ForeignKey("agent_clients.client_id"), nullable=False),
    Column("redirect_uri", String(2000), nullable=False),
    Column("redirect_uri_provided_explicitly", Boolean(), nullable=False),
    Column("code_challenge", String(128), nullable=False),
    Column("scopes", _JSON, nullable=False),
    Column("resource", String(2000)),
    Column("state", String(2000)),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("expires_at", _TIMESTAMP, nullable=False),
    Column("completed_at", _TIMESTAMP),
)

agent_connections = Table(
    "agent_connections",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("user_id", Uuid(), ForeignKey("users.id"), nullable=False, index=True),
    # The connection acts in this one role (decision D1).
    Column("role_assignment_id", Uuid(), ForeignKey("user_roles.id"), nullable=False),
    Column("client_id", String(64), ForeignKey("agent_clients.client_id"), nullable=False),
    Column("scopes", _JSON, nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("last_used_at", _TIMESTAMP),
    Column("revoked_at", _TIMESTAMP),
    Column("revoked_reason", String(40)),
    CheckConstraint("(revoked_at IS NULL) = (revoked_reason IS NULL)", name="revocation_reason"),
)

agent_authorization_codes = Table(
    "agent_authorization_codes",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("code_hash", String(64), nullable=False, unique=True),
    Column("client_id", String(64), ForeignKey("agent_clients.client_id"), nullable=False),
    Column("user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("role_assignment_id", Uuid(), ForeignKey("user_roles.id"), nullable=False),
    Column("scopes", _JSON, nullable=False),
    Column("code_challenge", String(128), nullable=False),
    Column("redirect_uri", String(2000), nullable=False),
    Column("redirect_uri_provided_explicitly", Boolean(), nullable=False),
    Column("resource", String(2000)),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("expires_at", _TIMESTAMP, nullable=False),
    Column("used_at", _TIMESTAMP),
    # The connection the code created; a replayed code revokes it.
    Column("connection_id", Uuid(), ForeignKey("agent_connections.id")),
)

agent_tokens = Table(
    "agent_tokens",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("connection_id", Uuid(), ForeignKey("agent_connections.id"), nullable=False, index=True),
    Column("kind", String(10), nullable=False),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("scopes", _JSON, nullable=False),
    Column("resource", String(2000)),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("expires_at", _TIMESTAMP, nullable=False),
    # A refresh token replaced by a newer one; presenting it again revokes the connection.
    Column("rotated_at", _TIMESTAMP),
    CheckConstraint("kind IN ('access', 'refresh')", name="kind"),
)


# RM-104: self-service password reset links. Only a hash of each token is kept; a link
# works once, until it expires or a newer request cancels it.
password_reset_tokens = Table(
    "password_reset_tokens",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("expires_at", _TIMESTAMP, nullable=False),
    Column("used_at", _TIMESTAMP),
    Column("cancelled_at", _TIMESTAMP),
    CheckConstraint("expires_at > created_at", name="lifetime"),
    CheckConstraint("used_at IS NULL OR cancelled_at IS NULL", name="used_or_cancelled"),
    Index("ix_password_reset_tokens_user_created", "user_id", "created_at"),
)

# RM-100: what each retired Reviewer / Examiner grant was, so the migration that turned
# them into Supervisor grants can be reversed. Written only by that migration.
rm100_reviewer_grants = Table(
    "rm100_reviewer_grants",
    metadata,
    Column("user_role_id", Uuid(), primary_key=True),
    # converted: now a Supervisor grant; deduplicated: revoked in favour of kept_user_role_id.
    Column("outcome", String(20), nullable=False),
    Column("kept_user_role_id", Uuid()),
    Column("migrated_at", _TIMESTAMP, nullable=False),
    # Rows ({table, column, id}) moved from this grant to the kept one.
    Column("moved_references", _JSON, nullable=False),
    # The kept grant's period before and after it widened to cover this grant, if it did.
    Column("kept_window", _JSON),
)
