"""Add research proposals with immutable, ordered revisions.

Revision ID: 20260926_0004
Revises: 20260926_0003
Create Date: 2026-09-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260926_0004"
down_revision: str | None = "20260926_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TIMESTAMP = sa.DateTime(timezone=True)
CURRENT_VERSION_FK = "fk_research_proposals_current_version_id_proposal_versions"


def upgrade() -> None:
    op.create_table(
        "research_proposals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(), nullable=False),
        sa.Column("department_id", sa.Uuid(), nullable=False),
        sa.Column("research_type", sa.String(30), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("current_version_id", sa.Uuid(), nullable=True),
        sa.Column("current_version_number", sa.Integer(), nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.Column("updated_at", TIMESTAMP, nullable=False),
        sa.Column("submitted_at", TIMESTAMP, nullable=True),
        sa.Column("decided_at", TIMESTAMP, nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_research_proposals"),
        sa.ForeignKeyConstraint(
            ["owner_user_id"], ["users.id"], name="fk_research_proposals_owner_user_id_users"
        ),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["departments.id"],
            name="fk_research_proposals_department_id_departments",
        ),
        sa.CheckConstraint(
            "research_type IN ('BSC_PROJECT', 'MASTERS_THESIS', 'FACULTY_RESEARCH')",
            name="ck_research_proposals_research_type",
        ),
        sa.CheckConstraint("status IN ('draft')", name="ck_research_proposals_status"),
        sa.CheckConstraint(
            "current_version_number >= 1", name="ck_research_proposals_current_version_number"
        ),
    )
    op.create_index("ix_research_proposals_owner_user_id", "research_proposals", ["owner_user_id"])
    op.create_index("ix_research_proposals_department_id", "research_proposals", ["department_id"])
    op.create_table(
        "proposal_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("abstract", sa.Text(), nullable=False),
        sa.Column(
            "keywords", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=False
        ),
        sa.Column("methodology_summary", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_proposal_versions"),
        sa.ForeignKeyConstraint(
            ["proposal_id"],
            ["research_proposals.id"],
            name="fk_proposal_versions_proposal_id_research_proposals",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_proposal_versions_created_by_users"
        ),
        sa.UniqueConstraint(
            "proposal_id", "version_number", name="uq_proposal_versions_proposal_id_version_number"
        ),
        sa.CheckConstraint("version_number >= 1", name="ck_proposal_versions_version_number"),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.create_foreign_key(
            CURRENT_VERSION_FK,
            "research_proposals",
            "proposal_versions",
            ["current_version_id"],
            ["id"],
        )
        op.execute(
            """
            CREATE FUNCTION proposal_versions_append_only() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'proposal_versions is append-only';
            END;
            $$
            """
        )
        op.execute(
            """
            CREATE TRIGGER proposal_versions_append_only
            BEFORE UPDATE OR DELETE ON proposal_versions
            FOR EACH ROW EXECUTE FUNCTION proposal_versions_append_only()
            """
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER proposal_versions_append_only ON proposal_versions")
        op.execute("DROP FUNCTION proposal_versions_append_only()")
        op.drop_constraint(CURRENT_VERSION_FK, "research_proposals", type_="foreignkey")
    op.drop_table("proposal_versions")
    op.drop_index("ix_research_proposals_department_id", table_name="research_proposals")
    op.drop_index("ix_research_proposals_owner_user_id", table_name="research_proposals")
    op.drop_table("research_proposals")
