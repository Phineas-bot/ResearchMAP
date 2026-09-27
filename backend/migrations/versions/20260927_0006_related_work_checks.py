"""Add the proposal semantic index and related-work checks.

Revision ID: 20260927_0006
Revises: 20260927_0005
Create Date: 2026-09-27
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260927_0006"
down_revision: str | None = "20260927_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMBEDDING_DIMENSIONS = 384
COMPLETION_STATE = (
    "(completed_at IS NULL AND started_at IS NULL AND index_version_id IS NULL"
    " AND ranking_version IS NULL AND corpus IS NULL)"
    " OR (completed_at IS NOT NULL AND started_at IS NOT NULL AND index_version_id IS NOT NULL"
    " AND ranking_version IS NOT NULL AND corpus IS NOT NULL)"
)


class _Vector(sa.types.UserDefinedType[list[float]]):
    cache_ok = True

    def get_col_spec(self, **kw: Any) -> str:
        return f"vector({EMBEDDING_DIMENSIONS})"


def upgrade() -> None:
    is_postgres = op.get_bind().dialect.name == "postgresql"
    json_type = postgresql.JSONB() if is_postgres else sa.JSON()
    if is_postgres:
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "knowledge_index_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("model_name", sa.String(200), nullable=False),
        sa.Column("model_revision", sa.String(64), nullable=False),
        sa.Column("weights_sha256", sa.String(64), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("preprocessing_version", sa.String(50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "model_name",
            "model_revision",
            "weights_sha256",
            "dimensions",
            "preprocessing_version",
            name="uq_knowledge_index_versions_identity",
        ),
        sa.CheckConstraint("dimensions > 0", name="dimensions"),
    )
    op.create_table(
        "proposal_text_embeddings",
        sa.Column(
            "index_version_id",
            sa.Uuid(),
            sa.ForeignKey("knowledge_index_versions.id"),
            primary_key=True,
        ),
        sa.Column(
            "proposal_version_id",
            sa.Uuid(),
            sa.ForeignKey("proposal_versions.id"),
            primary_key=True,
        ),
        sa.Column("field", sa.String(20), primary_key=True),
        sa.Column("text_sha256", sa.String(64), nullable=False),
        # Only PostgreSQL stores vectors; the SQLite migration check needs a stand-in.
        sa.Column("embedding", _Vector() if is_postgres else sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("field IN ('topic', 'method')", name="field"),
    )
    op.create_table(
        "proposal_overlap_analyses",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("proposal_id", sa.Uuid(), sa.ForeignKey("research_proposals.id"), nullable=False),
        sa.Column(
            "proposal_version_id", sa.Uuid(), sa.ForeignKey("proposal_versions.id"), nullable=False
        ),
        sa.Column("scope", sa.String(20), nullable=False),
        sa.Column(
            "scope_department_id", sa.Uuid(), sa.ForeignKey("departments.id"), nullable=False
        ),
        sa.Column("scope_owner_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("origin", sa.String(20), nullable=False),
        sa.Column("requested_by", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("background_jobs.id"), nullable=False),
        sa.Column("index_version_id", sa.Uuid(), sa.ForeignKey("knowledge_index_versions.id")),
        sa.Column("ranking_version", sa.String(50)),
        sa.Column("corpus", json_type),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("scope IN ('owner', 'department')", name="scope"),
        sa.CheckConstraint("(scope = 'owner') = (scope_owner_id IS NOT NULL)", name="scope_owner"),
        sa.CheckConstraint("origin IN ('request', 'submission')", name="origin"),
        sa.CheckConstraint("(origin = 'request') = (requested_by IS NOT NULL)", name="requester"),
        sa.CheckConstraint(COMPLETION_STATE, name="completion"),
    )
    op.create_index(
        "ix_proposal_overlap_analyses_lookup",
        "proposal_overlap_analyses",
        ["proposal_id", "scope", "scope_department_id", "requested_at"],
    )
    op.create_index(
        "ix_proposal_overlap_analyses_version",
        "proposal_overlap_analyses",
        ["proposal_version_id", "requested_at"],
    )
    op.create_index(
        "uq_proposal_overlap_analyses_submission",
        "proposal_overlap_analyses",
        ["proposal_version_id"],
        unique=True,
        postgresql_where=sa.text("origin = 'submission'"),
        sqlite_where=sa.text("origin = 'submission'"),
    )
    op.create_table(
        "proposal_overlap_matches",
        sa.Column(
            "analysis_id",
            sa.Uuid(),
            sa.ForeignKey("proposal_overlap_analyses.id"),
            primary_key=True,
        ),
        sa.Column("ordinal", sa.Integer(), primary_key=True),
        sa.Column(
            "matched_proposal_id",
            sa.Uuid(),
            sa.ForeignKey("research_proposals.id"),
            nullable=False,
        ),
        sa.Column(
            "matched_version_id", sa.Uuid(), sa.ForeignKey("proposal_versions.id"), nullable=False
        ),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("topic_similarity", sa.Float()),
        sa.Column("method_similarity", sa.Float()),
        sa.Column("topic_terms", json_type, nullable=False),
        sa.Column("method_terms", json_type, nullable=False),
        sa.Column("shared_keywords", json_type, nullable=False),
        sa.Column("same_research_type", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("analysis_id", "matched_version_id"),
        sa.CheckConstraint("ordinal BETWEEN 1 AND 5", name="ordinal"),
    )


def downgrade() -> None:
    # The vector extension stays installed: it is harmless and other schemas may use it.
    op.drop_table("proposal_overlap_matches")
    op.drop_index("uq_proposal_overlap_analyses_submission", "proposal_overlap_analyses")
    op.drop_index("ix_proposal_overlap_analyses_version", "proposal_overlap_analyses")
    op.drop_index("ix_proposal_overlap_analyses_lookup", "proposal_overlap_analyses")
    op.drop_table("proposal_overlap_analyses")
    op.drop_table("proposal_text_embeddings")
    op.drop_table("knowledge_index_versions")
