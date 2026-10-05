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
    Uuid,
    text,
)

from app.system.database import metadata

_TIMESTAMP = DateTime(timezone=True)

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
