"""Governed technology classifications for coverage analytics.

Revision ID: 20261012_0021
Revises: 20261011_0020
"""

import os

import sqlalchemy as sa
from alembic import op

revision = "20261012_0021"
down_revision = "20261011_0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "technologies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(80), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(code) BETWEEN 2 AND 80", name=op.f("ck_technologies_code_length")
        ),
        sa.CheckConstraint(
            "length(name) BETWEEN 2 AND 160", name=op.f("ck_technologies_name_length")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_technologies")),
        sa.UniqueConstraint("code", name=op.f("uq_technologies_code")),
    )
    op.create_table(
        "research_work_technologies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("research_work_id", sa.Uuid(), nullable=False),
        sa.Column("technology_id", sa.Uuid(), nullable=False),
        sa.Column("source_type", sa.String(50), nullable=False),
        sa.Column("source_record_id", sa.Uuid(), nullable=False),
        sa.Column("validation_state", sa.String(20), nullable=False),
        sa.Column("validated_by", sa.Uuid()),
        sa.Column("validated_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "validation_state IN ('UNVERIFIED', 'VERIFIED', 'REJECTED')",
            name=op.f("ck_research_work_technologies_validation_state"),
        ),
        sa.CheckConstraint(
            "(validation_state = 'VERIFIED') = "
            "(validated_at IS NOT NULL AND validated_by IS NOT NULL)",
            name=op.f("ck_research_work_technologies_verified_evidence"),
        ),
        sa.ForeignKeyConstraint(
            ["research_work_id"],
            ["research_works.id"],
            name=op.f("fk_research_work_technologies_research_work_id_research_works"),
        ),
        sa.ForeignKeyConstraint(
            ["technology_id"],
            ["technologies.id"],
            name=op.f("fk_research_work_technologies_technology_id_technologies"),
        ),
        sa.ForeignKeyConstraint(
            ["validated_by"],
            ["users.id"],
            name=op.f("fk_research_work_technologies_validated_by_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_work_technologies")),
        sa.UniqueConstraint(
            "research_work_id",
            "technology_id",
            name=op.f("uq_research_work_technologies_research_work_id_technology_id"),
        ),
    )
    op.create_index(
        "ix_research_work_technologies_technology",
        "research_work_technologies",
        ["technology_id", "validation_state"],
    )


def downgrade() -> None:
    if os.getenv("RESEARCHMAP_ENV", "development") not in {"development", "test"}:
        raise RuntimeError("RM-060 authoritative technology removal is forbidden in production")
    connection = op.get_bind()
    for table in ("research_work_technologies", "technologies"):
        if connection.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar_one():
            raise RuntimeError("RM-060 schema removal requires an empty development/test database")
    op.drop_index(
        "ix_research_work_technologies_technology",
        table_name="research_work_technologies",
    )
    op.drop_table("research_work_technologies")
    op.drop_table("technologies")
