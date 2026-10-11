"""Multilingual embeddings and paraphrase similarity (RM-106, ADR-018).

- **BGE-M3 everywhere.** The three derived vector columns change from 384 to 1024
  dimensions:
  - ``proposal_text_embeddings.embedding`` and ``document_chunk_embeddings.embedding``:
    the rows are deleted;
  - ``research_search_documents.embedding``: set to NULL with its index version, so
    keyword search keeps working until ``search_cli rebuild`` re-embeds.

  These are rebuildable projections of PostgreSQL text that is not touched (ADR-002,
  ADR-003). Stored reports keep the index version they recorded.
- **Similarity v2.** Piece runs, pieces, per-run vector matrices, labelled piece matches
  and explanations; ``similarity_reports`` gains ``compared_characters`` and
  ``stage_timings`` for v2 reports.

The downgrade is refused in production, and wherever v2 reports exist, so evidence is
never deleted. Otherwise it drops the v2 tables and columns and resets the vectors to 384
dimensions the same way.

Revision ID: 20261027_0036
Revises: 20261026_0035
"""

import os

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261027_0036"
down_revision = "20261026_0035"
branch_labels = None
depends_on = None

_TIMESTAMP = sa.DateTime(timezone=True)
_V2 = "submission-paraphrase-v2"


def _reset_vectors(dimensions: int) -> None:
    op.execute("DELETE FROM proposal_text_embeddings")
    op.execute("DELETE FROM document_chunk_embeddings")
    op.execute(
        "UPDATE research_search_documents SET embedding = NULL, index_version_id = NULL "
        "WHERE embedding IS NOT NULL OR index_version_id IS NOT NULL"
    )
    if op.get_bind().dialect.name != "postgresql":
        return  # Vectors are text columns outside PostgreSQL (migration tests only).
    for table in (
        "proposal_text_embeddings",
        "document_chunk_embeddings",
        "research_search_documents",
    ):
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN embedding TYPE vector({dimensions}) USING NULL"
        )


def upgrade() -> None:
    _reset_vectors(1024)
    op.add_column("similarity_reports", sa.Column("compared_characters", sa.Integer()))
    op.add_column(
        "similarity_reports",
        sa.Column("stage_timings", sa.JSON().with_variant(JSONB(), "postgresql")),
    )
    op.create_table(
        "similarity_piece_runs",
        sa.Column("processing_run_id", sa.Uuid(), nullable=False),
        sa.Column("submission_version_id", sa.Uuid(), nullable=False),
        sa.Column("segmentation_version", sa.String(50), nullable=False),
        sa.Column("piece_count", sa.Integer(), nullable=False),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.CheckConstraint("piece_count >= 0", name=op.f("ck_similarity_piece_runs_piece_count")),
        sa.ForeignKeyConstraint(
            ["processing_run_id"],
            ["document_processing_runs.id"],
            name=op.f("fk_similarity_piece_runs_processing_run_id_document_processing_runs"),
        ),
        sa.ForeignKeyConstraint(
            ["submission_version_id"],
            ["submission_versions.id"],
            name=op.f("fk_similarity_piece_runs_submission_version_id_submission_versions"),
        ),
        sa.PrimaryKeyConstraint("processing_run_id", name=op.f("pk_similarity_piece_runs")),
    )
    op.create_table(
        "similarity_pieces",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("processing_run_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.Column("page_number", sa.Integer()),
        sa.Column("page_start", sa.Integer(), nullable=False),
        sa.Column("page_end", sa.Integer(), nullable=False),
        sa.Column("normalized_sha256", sa.String(64), nullable=False),
        sa.Column("language", sa.String(3), nullable=False),
        sa.CheckConstraint("ordinal >= 1", name=op.f("ck_similarity_pieces_ordinal")),
        sa.CheckConstraint("end_offset > start_offset", name=op.f("ck_similarity_pieces_span")),
        sa.CheckConstraint(
            "length(normalized_sha256) = 64", name=op.f("ck_similarity_pieces_normalized_sha256")
        ),
        sa.ForeignKeyConstraint(
            ["processing_run_id"],
            ["similarity_piece_runs.processing_run_id"],
            name=op.f("fk_similarity_pieces_processing_run_id_similarity_piece_runs"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_similarity_pieces")),
        sa.UniqueConstraint(
            "processing_run_id",
            "ordinal",
            name=op.f("uq_similarity_pieces_processing_run_id_ordinal"),
        ),
    )
    op.create_table(
        "similarity_piece_vectors",
        sa.Column("processing_run_id", sa.Uuid(), nullable=False),
        sa.Column("index_version_id", sa.Uuid(), nullable=False),
        sa.Column("piece_count", sa.Integer(), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("vectors", sa.LargeBinary(), nullable=False),
        sa.Column("vectors_sha256", sa.String(64), nullable=False),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.CheckConstraint(
            "length(vectors) = piece_count * dimensions * 4",
            name=op.f("ck_similarity_piece_vectors_matrix_size"),
        ),
        sa.ForeignKeyConstraint(
            ["index_version_id"],
            ["knowledge_index_versions.id"],
            name=op.f("fk_similarity_piece_vectors_index_version_id_knowledge_index_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["processing_run_id"],
            ["similarity_piece_runs.processing_run_id"],
            name=op.f("fk_similarity_piece_vectors_processing_run_id_similarity_piece_runs"),
        ),
        sa.PrimaryKeyConstraint(
            "processing_run_id", "index_version_id", name=op.f("pk_similarity_piece_vectors")
        ),
    )
    op.create_table(
        "similarity_piece_matches",
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("target_piece_id", sa.Uuid(), nullable=False),
        sa.Column("source_piece_id", sa.Uuid(), nullable=False),
        sa.Column("source_submission_version_id", sa.Uuid(), nullable=False),
        sa.Column("source_processing_run_id", sa.Uuid(), nullable=False),
        sa.Column("source_research_work_id", sa.Uuid(), nullable=False),
        sa.Column("label", sa.String(20), nullable=False),
        sa.Column("word_overlap", sa.Float(), nullable=False),
        sa.Column("cosine", sa.Float(), nullable=False),
        sa.Column("confirmation_score", sa.Float()),
        sa.Column("entailment_score", sa.Float()),
        sa.Column("target_language", sa.String(3), nullable=False),
        sa.Column("source_language", sa.String(3), nullable=False),
        sa.CheckConstraint("ordinal >= 1", name=op.f("ck_similarity_piece_matches_ordinal")),
        sa.CheckConstraint(
            "label IN ('verbatim', 'paraphrase', 'related_topic')",
            name=op.f("ck_similarity_piece_matches_label"),
        ),
        sa.CheckConstraint(
            "word_overlap BETWEEN 0 AND 1", name=op.f("ck_similarity_piece_matches_word_overlap")
        ),
        sa.CheckConstraint(
            "cosine BETWEEN -1 AND 1", name=op.f("ck_similarity_piece_matches_cosine")
        ),
        sa.CheckConstraint(
            "confirmation_score IS NULL OR confirmation_score BETWEEN 0 AND 1",
            name=op.f("ck_similarity_piece_matches_confirmation_score"),
        ),
        sa.CheckConstraint(
            "entailment_score IS NULL OR entailment_score BETWEEN 0 AND 1",
            name=op.f("ck_similarity_piece_matches_entailment_score"),
        ),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["similarity_reports.id"],
            name=op.f("fk_similarity_piece_matches_report_id_similarity_reports"),
        ),
        sa.ForeignKeyConstraint(
            ["target_piece_id"],
            ["similarity_pieces.id"],
            name=op.f("fk_similarity_piece_matches_target_piece_id_similarity_pieces"),
        ),
        sa.ForeignKeyConstraint(
            ["source_piece_id"],
            ["similarity_pieces.id"],
            name=op.f("fk_similarity_piece_matches_source_piece_id_similarity_pieces"),
        ),
        sa.ForeignKeyConstraint(
            ["source_submission_version_id"],
            ["submission_versions.id"],
            name=op.f(
                "fk_similarity_piece_matches_source_submission_version_id_submission_versions"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["source_processing_run_id"],
            ["document_processing_runs.id"],
            name=op.f(
                "fk_similarity_piece_matches_source_processing_run_id_document_processing_runs"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["source_research_work_id"],
            ["research_works.id"],
            name=op.f("fk_similarity_piece_matches_source_research_work_id_research_works"),
        ),
        sa.PrimaryKeyConstraint("report_id", "ordinal", name=op.f("pk_similarity_piece_matches")),
        sa.UniqueConstraint(
            "report_id",
            "target_piece_id",
            "source_piece_id",
            name=op.f("uq_similarity_piece_matches_report_id_target_piece_id_source_piece_id"),
        ),
    )
    op.create_index(
        "ix_similarity_piece_matches_source",
        "similarity_piece_matches",
        ["report_id", "source_research_work_id"],
    )
    op.create_table(
        "similarity_explanations",
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("match_ordinal", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("explanation", sa.Text()),
        sa.Column("citations", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("provenance", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("unavailable_reason", sa.String(50)),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.CheckConstraint(
            "status IN ('COMPLETE', 'UNAVAILABLE')", name=op.f("ck_similarity_explanations_status")
        ),
        sa.CheckConstraint(
            "(status = 'COMPLETE' AND explanation IS NOT NULL AND unavailable_reason IS NULL) OR "
            "(status = 'UNAVAILABLE' AND explanation IS NULL AND unavailable_reason IS NOT NULL)",
            name=op.f("ck_similarity_explanations_outcome"),
        ),
        sa.ForeignKeyConstraint(
            ["report_id", "match_ordinal"],
            ["similarity_piece_matches.report_id", "similarity_piece_matches.ordinal"],
            name=op.f("fk_similarity_explanations_report_id_similarity_piece_matches"),
        ),
        sa.PrimaryKeyConstraint(
            "report_id", "match_ordinal", name=op.f("pk_similarity_explanations")
        ),
    )


def downgrade() -> None:
    environment = os.getenv("RESEARCHMAP_ENV", "development")
    if environment not in {"development", "test"}:
        raise RuntimeError("RM-106 schema removal is forbidden in production; preserve evidence")
    connection = op.get_bind()
    if connection.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM similarity_reports WHERE algorithm_version = :v)"),
        {"v": _V2},
    ).scalar_one():
        raise RuntimeError(
            "RM-106 schema removal requires a database without v2 similarity reports"
        )
    op.drop_table("similarity_explanations")
    op.drop_index("ix_similarity_piece_matches_source", table_name="similarity_piece_matches")
    op.drop_table("similarity_piece_matches")
    op.drop_table("similarity_piece_vectors")
    op.drop_table("similarity_pieces")
    op.drop_table("similarity_piece_runs")
    op.drop_column("similarity_reports", "stage_timings")
    op.drop_column("similarity_reports", "compared_characters")
    _reset_vectors(384)
