"""Authorized hybrid research search projection.

Revision ID: 20261009_0018
Revises: 20261008_0017
"""

import os

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261009_0018"
down_revision = "20261008_0017"
branch_labels = None
depends_on = None


class _Vector(sa.types.UserDefinedType[list[float]]):
    cache_ok = True

    def get_col_spec(self, **_kw: object) -> str:
        return "vector(384)"


def upgrade() -> None:
    is_postgres = op.get_bind().dialect.name == "postgresql"
    if is_postgres:
        op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.create_table(
        "research_search_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("submission_version_id", sa.Uuid(), nullable=False),
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("research_work_id", sa.Uuid(), nullable=False),
        sa.Column("processing_run_id", sa.Uuid(), nullable=False),
        sa.Column("index_version_id", sa.Uuid()),
        sa.Column("configuration_version", sa.String(50), nullable=False),
        sa.Column("source_digest", sa.String(64), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("abstract", sa.Text(), nullable=False),
        sa.Column("keywords", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("permitted_text", sa.Text(), nullable=False),
        sa.Column("metadata_provenance", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("embedding", _Vector() if is_postgres else sa.Text()),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(source_digest) = 64", name=op.f("ck_research_search_documents_source_digest")
        ),
        sa.ForeignKeyConstraint(
            ["index_version_id"],
            ["knowledge_index_versions.id"],
            name=op.f("fk_research_search_documents_index_version_id_knowledge_index_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["processing_run_id"],
            ["document_processing_runs.id"],
            ondelete="CASCADE",
            name=op.f("fk_research_search_documents_processing_run_id_document_processing_runs"),
        ),
        sa.ForeignKeyConstraint(
            ["research_work_id"],
            ["research_works.id"],
            name=op.f("fk_research_search_documents_research_work_id_research_works"),
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"],
            ["submissions.id"],
            name=op.f("fk_research_search_documents_submission_id_submissions"),
        ),
        sa.ForeignKeyConstraint(
            ["submission_version_id"],
            ["submission_versions.id"],
            ondelete="CASCADE",
            name=op.f("fk_research_search_documents_submission_version_id_submission_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_search_documents")),
        sa.UniqueConstraint(
            "submission_version_id",
            name=op.f("uq_research_search_documents_submission_version_id"),
        ),
    )
    op.create_index(
        "ix_research_search_documents_work",
        "research_search_documents",
        ["research_work_id", "submitted_at"],
    )
    if is_postgres:
        op.execute(
            "CREATE INDEX ix_research_search_documents_text ON research_search_documents "
            "USING gin (to_tsvector('simple', title || ' ' || abstract || ' ' || "
            "keywords::text || ' ' || permitted_text))"
        )
        op.execute(
            "CREATE INDEX ix_research_search_documents_title_trgm ON research_search_documents "
            "USING gin (title gin_trgm_ops)"
        )
    op.create_table(
        "research_search_states",
        sa.Column("submission_version_id", sa.Uuid(), nullable=False),
        sa.Column("research_work_id", sa.Uuid(), nullable=False),
        sa.Column("source_digest", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("failure_code", sa.String(50)),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "length(source_digest) = 64", name=op.f("ck_research_search_states_source_digest")
        ),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'PROCESSING', 'READY', 'FAILED')",
            name=op.f("ck_research_search_states_status"),
        ),
        sa.CheckConstraint(
            "(status IN ('QUEUED', 'PROCESSING') AND completed_at IS NULL) OR "
            "(status IN ('READY', 'FAILED') AND completed_at IS NOT NULL)",
            name=op.f("ck_research_search_states_terminal_time"),
        ),
        sa.CheckConstraint(
            "status <> 'FAILED' OR failure_code IS NOT NULL",
            name=op.f("ck_research_search_states_failed_reason"),
        ),
        sa.ForeignKeyConstraint(
            ["research_work_id"],
            ["research_works.id"],
            name=op.f("fk_research_search_states_research_work_id_research_works"),
        ),
        sa.ForeignKeyConstraint(
            ["submission_version_id"],
            ["submission_versions.id"],
            ondelete="CASCADE",
            name=op.f("fk_research_search_states_submission_version_id_submission_versions"),
        ),
        sa.PrimaryKeyConstraint(
            "submission_version_id", name=op.f("pk_research_search_states")
        ),
    )
    op.create_index(
        "ix_research_search_states_work",
        "research_search_states",
        ["research_work_id", "status"],
    )


def downgrade() -> None:
    if os.getenv("RESEARCHMAP_ENV", "development") not in {"development", "test"}:
        raise RuntimeError("RM-050 search projection removal is forbidden in production")
    connection = op.get_bind()
    for table in ("research_search_states", "research_search_documents"):
        if connection.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar_one():
            raise RuntimeError("RM-050 schema removal requires an empty development/test database")
    op.drop_index("ix_research_search_states_work", table_name="research_search_states")
    op.drop_table("research_search_states")
    if connection.dialect.name == "postgresql":
        op.execute("DROP INDEX ix_research_search_documents_title_trgm")
        op.execute("DROP INDEX ix_research_search_documents_text")
    op.drop_index("ix_research_search_documents_work", table_name="research_search_documents")
    op.drop_table("research_search_documents")
