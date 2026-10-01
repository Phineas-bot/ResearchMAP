"""Governed research areas and provenance-bearing relationships.

Revision ID: 20261011_0020
Revises: 20261010_0019
"""

import os

import sqlalchemy as sa
from alembic import op

revision = "20261011_0020"
down_revision = "20261010_0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "research_areas",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(80), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(code) BETWEEN 2 AND 80", name=op.f("ck_research_areas_code_length")
        ),
        sa.CheckConstraint(
            "length(name) BETWEEN 2 AND 160", name=op.f("ck_research_areas_name_length")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_areas")),
        sa.UniqueConstraint("code", name=op.f("uq_research_areas_code")),
    )
    op.create_table(
        "research_work_areas",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("research_work_id", sa.Uuid(), nullable=False),
        sa.Column("research_area_id", sa.Uuid(), nullable=False),
        sa.Column("source_type", sa.String(50), nullable=False),
        sa.Column("source_record_id", sa.Uuid(), nullable=False),
        sa.Column("validation_state", sa.String(20), nullable=False),
        sa.Column("validated_by", sa.Uuid()),
        sa.Column("validated_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "validation_state IN ('UNVERIFIED', 'VERIFIED', 'REJECTED')",
            name=op.f("ck_research_work_areas_validation_state"),
        ),
        sa.CheckConstraint(
            "(validation_state = 'VERIFIED') = "
            "(validated_at IS NOT NULL AND validated_by IS NOT NULL)",
            name=op.f("ck_research_work_areas_verified_evidence"),
        ),
        sa.ForeignKeyConstraint(
            ["research_area_id"],
            ["research_areas.id"],
            name=op.f("fk_research_work_areas_research_area_id_research_areas"),
        ),
        sa.ForeignKeyConstraint(
            ["research_work_id"],
            ["research_works.id"],
            name=op.f("fk_research_work_areas_research_work_id_research_works"),
        ),
        sa.ForeignKeyConstraint(
            ["validated_by"], ["users.id"], name=op.f("fk_research_work_areas_validated_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_work_areas")),
        sa.UniqueConstraint(
            "research_work_id",
            "research_area_id",
            name=op.f("uq_research_work_areas_research_work_id_research_area_id"),
        ),
    )
    op.create_index(
        "ix_research_work_areas_area",
        "research_work_areas",
        ["research_area_id", "validation_state"],
    )
    op.create_table(
        "research_relationships",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_work_id", sa.Uuid(), nullable=False),
        sa.Column("target_work_id", sa.Uuid(), nullable=False),
        sa.Column("relationship_type", sa.String(30), nullable=False),
        sa.Column("basis", sa.String(60), nullable=False),
        sa.Column("source_type", sa.String(50), nullable=False),
        sa.Column("source_record_id", sa.Uuid(), nullable=False),
        sa.Column("confidence", sa.Float()),
        sa.Column("validation_state", sa.String(20), nullable=False),
        sa.Column("validated_by", sa.Uuid()),
        sa.Column("validated_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "source_work_id <> target_work_id",
            name=op.f("ck_research_relationships_distinct_works"),
        ),
        sa.CheckConstraint(
            "relationship_type IN ('RELATED_TO', 'EXTENDS', 'INSPIRED_BY')",
            name=op.f("ck_research_relationships_relationship_type"),
        ),
        sa.CheckConstraint(
            "validation_state IN ('UNVERIFIED', 'VERIFIED', 'REJECTED')",
            name=op.f("ck_research_relationships_validation_state"),
        ),
        sa.CheckConstraint(
            "(validation_state = 'VERIFIED') = "
            "(validated_at IS NOT NULL AND validated_by IS NOT NULL)",
            name=op.f("ck_research_relationships_verified_evidence"),
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR confidence BETWEEN 0 AND 1",
            name=op.f("ck_research_relationships_confidence"),
        ),
        sa.ForeignKeyConstraint(
            ["source_work_id"],
            ["research_works.id"],
            name=op.f("fk_research_relationships_source_work_id_research_works"),
        ),
        sa.ForeignKeyConstraint(
            ["target_work_id"],
            ["research_works.id"],
            name=op.f("fk_research_relationships_target_work_id_research_works"),
        ),
        sa.ForeignKeyConstraint(
            ["validated_by"],
            ["users.id"],
            name=op.f("fk_research_relationships_validated_by_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_relationships")),
        sa.UniqueConstraint(
            "source_work_id",
            "target_work_id",
            "relationship_type",
            name=op.f("uq_research_relationships_source_work_id_target_work_id_relationship_type"),
        ),
    )
    op.create_index(
        "ix_research_relationships_source",
        "research_relationships",
        ["source_work_id", "validation_state"],
    )
    op.create_index(
        "ix_research_relationships_target",
        "research_relationships",
        ["target_work_id", "validation_state"],
    )


def downgrade() -> None:
    if os.getenv("RESEARCHMAP_ENV", "development") not in {"development", "test"}:
        raise RuntimeError("RM-052 authoritative relationship removal is forbidden in production")
    connection = op.get_bind()
    for table in ("research_relationships", "research_work_areas", "research_areas"):
        if connection.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar_one():
            raise RuntimeError("RM-052 schema removal requires an empty development/test database")
    op.drop_index("ix_research_relationships_target", table_name="research_relationships")
    op.drop_index("ix_research_relationships_source", table_name="research_relationships")
    op.drop_table("research_relationships")
    op.drop_index("ix_research_work_areas_area", table_name="research_work_areas")
    op.drop_table("research_work_areas")
    op.drop_table("research_areas")
