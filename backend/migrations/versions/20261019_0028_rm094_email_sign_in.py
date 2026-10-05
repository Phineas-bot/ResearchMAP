"""University-email sign-in and the remembered active role (RM-094).

- ``email_sign_in_codes`` keeps one hashed personal code per allowed address. An address
  without an account holds its code until the first sign-in creates the account.
- ``users.last_active_role_assignment_id`` is the role a new session starts in.

Revision ID: 20261019_0028
Revises: 20261018_0027
"""

import os

import sqlalchemy as sa
from alembic import op

revision = "20261019_0028"
down_revision = "20261018_0027"
branch_labels = None
depends_on = None

TIMESTAMP = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "email_sign_in_codes",
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("code_hash", sa.String(255), nullable=True),
        sa.Column("issued_at", TIMESTAMP, nullable=True),
        sa.Column("last_sent_at", TIMESTAMP, nullable=False),
        sa.Column("failed_attempts", sa.Integer(), nullable=False),
        sa.Column("locked_until", TIMESTAMP, nullable=True),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.Column("updated_at", TIMESTAMP, nullable=False),
        sa.PrimaryKeyConstraint("email", name="pk_email_sign_in_codes"),
        sa.UniqueConstraint("user_id", name="uq_email_sign_in_codes_user_id"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_email_sign_in_codes_user_id_users"
        ),
        sa.CheckConstraint("email = lower(email)", name="ck_email_sign_in_codes_email_normalized"),
        sa.CheckConstraint("failed_attempts >= 0", name="ck_email_sign_in_codes_failed_attempts"),
        sa.CheckConstraint(
            "(code_hash IS NULL) = (issued_at IS NULL)",
            name="ck_email_sign_in_codes_code_issued",
        ),
    )
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("last_active_role_assignment_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_users_last_active_role_assignment_id_user_roles",
            "user_roles",
            ["last_active_role_assignment_id"],
            ["id"],
        )


def downgrade() -> None:
    if os.getenv("RESEARCHMAP_ENV", "development") not in {"development", "test"}:
        raise RuntimeError("RM-094 sign-in removal is forbidden in production")
    connection = op.get_bind()
    if connection.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM users WHERE password_hash IS NULL)")
    ).scalar_one():
        raise RuntimeError("RM-094 removal would strand accounts that sign in by email code")
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint(
            "fk_users_last_active_role_assignment_id_user_roles", type_="foreignkey"
        )
        batch.drop_column("last_active_role_assignment_id")
    op.drop_table("email_sign_in_codes")
