"""Add organization, identity, sessions, role assignments, and audit records.

Revision ID: 20260926_0003
Revises: 20260926_0002
Create Date: 2026-09-26
"""

from collections.abc import Sequence
from uuid import NAMESPACE_URL, UUID, uuid5

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260926_0003"
down_revision: str | None = "20260926_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TIMESTAMP = sa.DateTime(timezone=True)
JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
STATUS_CHECK = "status IN ('active', 'inactive')"

# The V1 role catalogue. Capabilities are code-level policy in app.identity.policy.
ROLE_CATALOGUE = (
    ("researcher", "Researcher", "department"),
    ("supervisor", "Supervisor", "department"),
    ("reviewer", "Reviewer / Examiner", "department"),
    ("department_coordinator", "Department Coordinator", "department"),
    ("faculty_administrator", "Faculty Administrator / Dean", "faculty"),
    ("research_administrator", "Research Administrator", "institution"),
    ("system_administrator", "System Administrator", "institution"),
)


def role_id(code: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"researchmap:role:{code}")


def upgrade() -> None:
    op.create_table(
        "faculties",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_faculties"),
        sa.UniqueConstraint("code", name="uq_faculties_code"),
        sa.CheckConstraint(STATUS_CHECK, name="ck_faculties_status"),
    )
    op.create_table(
        "departments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("faculty_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_departments"),
        sa.ForeignKeyConstraint(
            ["faculty_id"], ["faculties.id"], name="fk_departments_faculty_id_faculties"
        ),
        sa.UniqueConstraint("faculty_id", "code", name="uq_departments_faculty_id_code"),
        sa.CheckConstraint(STATUS_CHECK, name="ck_departments_status"),
    )
    op.create_index("ix_departments_faculty_id", "departments", ["faculty_id"])
    op.create_table(
        "academic_periods",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_academic_periods"),
        sa.UniqueConstraint("code", name="uq_academic_periods_code"),
        sa.CheckConstraint("ends_on > starts_on", name="ck_academic_periods_date_range"),
        sa.CheckConstraint(STATUS_CHECK, name="ck_academic_periods_status"),
    )

    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=True),
        sa.Column("password_change_required", sa.Boolean(), nullable=False),
        sa.Column("failed_sign_in_count", sa.Integer(), nullable=False),
        sa.Column("locked_until", TIMESTAMP, nullable=True),
        sa.Column("last_sign_in_at", TIMESTAMP, nullable=True),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.Column("updated_at", TIMESTAMP, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.CheckConstraint(STATUS_CHECK, name="ck_users_status"),
        sa.CheckConstraint("email = lower(email)", name="ck_users_email_normalized"),
        sa.CheckConstraint("failed_sign_in_count >= 0", name="ck_users_failed_sign_in_count"),
    )
    roles = op.create_table(
        "roles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(50), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("scope_level", sa.String(20), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_roles"),
        sa.UniqueConstraint("code", name="uq_roles_code"),
        sa.CheckConstraint(
            "scope_level IN ('institution', 'faculty', 'department')",
            name="ck_roles_scope_level",
        ),
    )
    op.bulk_insert(
        roles,
        [
            {"id": role_id(code), "code": code, "name": name, "scope_level": level}
            for code, name, level in ROLE_CATALOGUE
        ],
    )
    op.create_table(
        "user_roles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=False),
        sa.Column("faculty_id", sa.Uuid(), nullable=True),
        sa.Column("department_id", sa.Uuid(), nullable=True),
        sa.Column("starts_at", TIMESTAMP, nullable=False),
        sa.Column("ends_at", TIMESTAMP, nullable=True),
        sa.Column("granted_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.Column("revoked_at", TIMESTAMP, nullable=True),
        sa.Column("revoked_by", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_user_roles"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_user_roles_user_id_users"),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], name="fk_user_roles_role_id_roles"),
        sa.ForeignKeyConstraint(
            ["faculty_id"], ["faculties.id"], name="fk_user_roles_faculty_id_faculties"
        ),
        sa.ForeignKeyConstraint(
            ["department_id"], ["departments.id"], name="fk_user_roles_department_id_departments"
        ),
        sa.ForeignKeyConstraint(
            ["granted_by"], ["users.id"], name="fk_user_roles_granted_by_users"
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by"], ["users.id"], name="fk_user_roles_revoked_by_users"
        ),
        sa.CheckConstraint(
            "faculty_id IS NULL OR department_id IS NULL", name="ck_user_roles_single_scope"
        ),
        sa.CheckConstraint(
            "ends_at IS NULL OR ends_at > starts_at", name="ck_user_roles_effective_range"
        ),
    )
    op.create_index("ix_user_roles_user_id", "user_roles", ["user_id"])
    op.create_index(
        "uq_user_roles_active_assignment",
        "user_roles",
        ["user_id", "role_id", "faculty_id", "department_id"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
        postgresql_nulls_not_distinct=True,
    )
    op.create_table(
        "researcher_profiles",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("institutional_identifier", sa.String(100), nullable=True),
        sa.Column("department_id", sa.Uuid(), nullable=False),
        sa.Column("researcher_type", sa.String(30), nullable=False),
        sa.Column("orcid", sa.String(19), nullable=True),
        sa.Column("profile_visibility", sa.String(20), nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.Column("updated_at", TIMESTAMP, nullable=False),
        sa.PrimaryKeyConstraint("user_id", name="pk_researcher_profiles"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_researcher_profiles_user_id_users"
        ),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["departments.id"],
            name="fk_researcher_profiles_department_id_departments",
        ),
        sa.UniqueConstraint(
            "institutional_identifier", name="uq_researcher_profiles_institutional_identifier"
        ),
        sa.CheckConstraint(
            "researcher_type IN ('bsc_student', 'masters_student', 'faculty_researcher')",
            name="ck_researcher_profiles_researcher_type",
        ),
        sa.CheckConstraint(
            "profile_visibility IN ('internal', 'restricted')",
            name="ck_researcher_profiles_visibility",
        ),
    )
    op.create_index(
        "ix_researcher_profiles_department_id", "researcher_profiles", ["department_id"]
    )
    op.create_table(
        "auth_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("csrf_token", sa.String(64), nullable=False),
        sa.Column("active_role_assignment_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.Column("last_seen_at", TIMESTAMP, nullable=False),
        sa.Column("idle_expires_at", TIMESTAMP, nullable=False),
        sa.Column("absolute_expires_at", TIMESTAMP, nullable=False),
        sa.Column("revoked_at", TIMESTAMP, nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_auth_sessions"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_auth_sessions_user_id_users"),
        sa.ForeignKeyConstraint(
            ["active_role_assignment_id"],
            ["user_roles.id"],
            name="fk_auth_sessions_active_role_assignment_id_user_roles",
        ),
        sa.UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])

    op.create_table(
        "audit_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", TIMESTAMP, nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("actor_role", sa.String(50), nullable=True),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("resource_type", sa.String(50), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=True),
        sa.Column("request_id", sa.String(64), nullable=True),
        sa.Column("details", JSON_TYPE, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_audit_records"),
    )
    op.create_index("ix_audit_records_actor_user_id", "audit_records", ["actor_user_id"])
    op.create_index("ix_audit_records_resource_id", "audit_records", ["resource_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """
            CREATE FUNCTION audit_records_append_only() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'audit_records is append-only';
            END;
            $$
            """
        )
        op.execute(
            """
            CREATE TRIGGER audit_records_append_only
            BEFORE UPDATE OR DELETE ON audit_records
            FOR EACH ROW EXECUTE FUNCTION audit_records_append_only()
            """
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER audit_records_append_only ON audit_records")
        op.execute("DROP FUNCTION audit_records_append_only()")
    op.drop_index("ix_audit_records_resource_id", table_name="audit_records")
    op.drop_index("ix_audit_records_actor_user_id", table_name="audit_records")
    op.drop_table("audit_records")
    op.drop_index("ix_auth_sessions_user_id", table_name="auth_sessions")
    op.drop_table("auth_sessions")
    op.drop_index("ix_researcher_profiles_department_id", table_name="researcher_profiles")
    op.drop_table("researcher_profiles")
    op.drop_index("uq_user_roles_active_assignment", table_name="user_roles")
    op.drop_index("ix_user_roles_user_id", table_name="user_roles")
    op.drop_table("user_roles")
    op.drop_table("roles")
    op.drop_table("users")
    op.drop_table("academic_periods")
    op.drop_index("ix_departments_faculty_id", table_name="departments")
    op.drop_table("departments")
    op.drop_table("faculties")
