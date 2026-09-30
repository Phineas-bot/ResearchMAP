"""Explainable internal similarity reports and exact chunk vectors.

Revision ID: 20261008_0017
Revises: 20261007_0016
"""

import os

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261008_0017"
down_revision = "20261007_0016"
branch_labels = None
depends_on = None


class _Vector(sa.types.UserDefinedType[list[float]]):
    cache_ok = True

    def get_col_spec(self, **_kw: object) -> str:
        return "vector(384)"


def upgrade() -> None:
    is_postgres = op.get_bind().dialect.name == "postgresql"
    op.create_table(
        "similarity_corpus_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("faculty_id", sa.Uuid(), nullable=False),
        sa.Column("definition", sa.String(80), nullable=False),
        sa.Column("members", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("exclusions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(digest) = 64", name=op.f("ck_similarity_corpus_versions_digest")
        ),
        sa.ForeignKeyConstraint(
            ["faculty_id"],
            ["faculties.id"],
            name=op.f("fk_similarity_corpus_versions_faculty_id_faculties"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_similarity_corpus_versions")),
        sa.UniqueConstraint("digest", name=op.f("uq_similarity_corpus_versions_digest")),
    )
    op.create_table(
        "document_chunk_embeddings",
        sa.Column("index_version_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_id", sa.Uuid(), nullable=False),
        sa.Column("submission_version_id", sa.Uuid(), nullable=False),
        sa.Column("processing_run_id", sa.Uuid(), nullable=False),
        sa.Column("text_sha256", sa.String(64), nullable=False),
        sa.Column("embedding", _Vector() if is_postgres else sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(text_sha256) = 64", name=op.f("ck_document_chunk_embeddings_text_sha256")
        ),
        sa.ForeignKeyConstraint(
            ["chunk_id"],
            ["document_chunks.id"],
            ondelete="CASCADE",
            name=op.f("fk_document_chunk_embeddings_chunk_id_document_chunks"),
        ),
        sa.ForeignKeyConstraint(
            ["index_version_id"],
            ["knowledge_index_versions.id"],
            name=op.f("fk_document_chunk_embeddings_index_version_id_knowledge_index_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["processing_run_id"],
            ["document_processing_runs.id"],
            ondelete="CASCADE",
            name=op.f("fk_document_chunk_embeddings_processing_run_id_document_processing_runs"),
        ),
        sa.ForeignKeyConstraint(
            ["submission_version_id"],
            ["submission_versions.id"],
            name=op.f("fk_document_chunk_embeddings_submission_version_id_submission_versions"),
        ),
        sa.PrimaryKeyConstraint(
            "index_version_id", "chunk_id", name=op.f("pk_document_chunk_embeddings")
        ),
    )
    op.create_index(
        "ix_document_chunk_embeddings_run", "document_chunk_embeddings", ["processing_run_id"]
    )
    op.create_table(
        "similarity_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("submission_version_id", sa.Uuid(), nullable=False),
        sa.Column("processing_run_id", sa.Uuid(), nullable=False),
        sa.Column("corpus_version_id", sa.Uuid(), nullable=False),
        sa.Column("index_version_id", sa.Uuid()),
        sa.Column("rerun_of_report_id", sa.Uuid()),
        sa.Column("job_id", sa.Uuid()),
        sa.Column("requested_by", sa.Uuid()),
        sa.Column("idempotency_key", sa.String(100)),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("algorithm_version", sa.String(80), nullable=False),
        sa.Column("configuration", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("configuration_digest", sa.String(64), nullable=False),
        sa.Column("input_digest", sa.String(64), nullable=False),
        sa.Column("failure_code", sa.String(80)),
        sa.Column("failure_retryable", sa.Boolean(), nullable=False),
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'PROCESSING', 'COMPLETE', 'FAILED')",
            name=op.f("ck_similarity_reports_status"),
        ),
        sa.CheckConstraint(
            "length(configuration_digest) = 64",
            name=op.f("ck_similarity_reports_configuration_digest"),
        ),
        sa.CheckConstraint(
            "length(input_digest) = 64", name=op.f("ck_similarity_reports_input_digest")
        ),
        sa.CheckConstraint(
            "(requested_by IS NULL AND idempotency_key IS NULL) OR "
            "(requested_by IS NOT NULL AND idempotency_key IS NOT NULL)",
            name=op.f("ck_similarity_reports_request_identity"),
        ),
        sa.CheckConstraint(
            "(status IN ('QUEUED', 'PROCESSING') AND completed_at IS NULL) OR "
            "(status IN ('COMPLETE', 'FAILED') AND completed_at IS NOT NULL)",
            name=op.f("ck_similarity_reports_terminal_time"),
        ),
        sa.CheckConstraint(
            "status <> 'FAILED' OR failure_code IS NOT NULL",
            name=op.f("ck_similarity_reports_failed_reason"),
        ),
        sa.ForeignKeyConstraint(
            ["corpus_version_id"],
            ["similarity_corpus_versions.id"],
            name=op.f("fk_similarity_reports_corpus_version_id_similarity_corpus_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["index_version_id"],
            ["knowledge_index_versions.id"],
            name=op.f("fk_similarity_reports_index_version_id_knowledge_index_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["background_jobs.id"],
            name=op.f("fk_similarity_reports_job_id_background_jobs"),
        ),
        sa.ForeignKeyConstraint(
            ["processing_run_id"],
            ["document_processing_runs.id"],
            name=op.f("fk_similarity_reports_processing_run_id_document_processing_runs"),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["users.id"], name=op.f("fk_similarity_reports_requested_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["rerun_of_report_id"],
            ["similarity_reports.id"],
            name=op.f("fk_similarity_reports_rerun_of_report_id_similarity_reports"),
        ),
        sa.ForeignKeyConstraint(
            ["submission_version_id"],
            ["submission_versions.id"],
            name=op.f("fk_similarity_reports_submission_version_id_submission_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_similarity_reports")),
        sa.UniqueConstraint("job_id", name=op.f("uq_similarity_reports_job_id")),
    )
    op.create_index(
        "ix_similarity_reports_version_time",
        "similarity_reports",
        ["submission_version_id", "queued_at"],
    )
    op.create_index(
        "uq_similarity_reports_initial",
        "similarity_reports",
        ["submission_version_id"],
        unique=True,
        postgresql_where=sa.text("rerun_of_report_id IS NULL"),
    )
    op.create_index(
        "uq_similarity_reports_request_key",
        "similarity_reports",
        ["requested_by", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("requested_by IS NOT NULL"),
    )
    op.create_table(
        "similarity_matches",
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("target_chunk_id", sa.Uuid(), nullable=False),
        sa.Column("source_chunk_id", sa.Uuid(), nullable=False),
        sa.Column("source_submission_version_id", sa.Uuid(), nullable=False),
        sa.Column("source_processing_run_id", sa.Uuid(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("target_text_sha256", sa.String(64), nullable=False),
        sa.Column("source_text_sha256", sa.String(64), nullable=False),
        sa.Column("target_coordinates", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("source_coordinates", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("target_excerpt", sa.Text(), nullable=False),
        sa.Column("source_excerpt", sa.Text(), nullable=False),
        sa.CheckConstraint("ordinal BETWEEN 1 AND 20", name=op.f("ck_similarity_matches_ordinal")),
        sa.CheckConstraint("score BETWEEN -1 AND 1", name=op.f("ck_similarity_matches_score")),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["similarity_reports.id"],
            name=op.f("fk_similarity_matches_report_id_similarity_reports"),
        ),
        sa.ForeignKeyConstraint(
            ["source_chunk_id"],
            ["document_chunks.id"],
            name=op.f("fk_similarity_matches_source_chunk_id_document_chunks"),
        ),
        sa.ForeignKeyConstraint(
            ["source_processing_run_id"],
            ["document_processing_runs.id"],
            name=op.f("fk_similarity_matches_source_processing_run_id_document_processing_runs"),
        ),
        sa.ForeignKeyConstraint(
            ["source_submission_version_id"],
            ["submission_versions.id"],
            name=op.f("fk_similarity_matches_source_submission_version_id_submission_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["target_chunk_id"],
            ["document_chunks.id"],
            name=op.f("fk_similarity_matches_target_chunk_id_document_chunks"),
        ),
        sa.PrimaryKeyConstraint("report_id", "ordinal", name=op.f("pk_similarity_matches")),
        sa.UniqueConstraint(
            "report_id",
            "target_chunk_id",
            "source_chunk_id",
            name=op.f("uq_similarity_matches_report_id_target_chunk_id_source_chunk_id"),
        ),
    )
    if is_postgres:
        op.execute(
            """
            CREATE FUNCTION reject_similarity_corpus_change() RETURNS trigger AS $$
            BEGIN RAISE EXCEPTION 'similarity corpus versions are immutable'; END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER similarity_corpus_versions_immutable
            BEFORE UPDATE OR DELETE ON similarity_corpus_versions
            FOR EACH ROW EXECUTE FUNCTION reject_similarity_corpus_change();

            CREATE FUNCTION reject_similarity_match_change() RETURNS trigger AS $$
            BEGIN RAISE EXCEPTION 'similarity matches are append-only'; END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER similarity_matches_append_only
            BEFORE UPDATE OR DELETE ON similarity_matches
            FOR EACH ROW EXECUTE FUNCTION reject_similarity_match_change();

            CREATE FUNCTION protect_terminal_similarity_report() RETURNS trigger AS $$
            BEGIN
                IF TG_OP = 'DELETE' OR OLD.status IN ('COMPLETE', 'FAILED') THEN
                    RAISE EXCEPTION 'terminal similarity reports are immutable';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER similarity_reports_terminal_immutable
            BEFORE UPDATE OR DELETE ON similarity_reports
            FOR EACH ROW EXECUTE FUNCTION protect_terminal_similarity_report();
            """
        )


def downgrade() -> None:
    environment = os.getenv("RESEARCHMAP_ENV", "development")
    if environment not in {"development", "test"}:
        raise RuntimeError(
            "RM-042 schema removal is forbidden in production; preserve similarity evidence"
        )
    connection = op.get_bind()
    for table in (
        "similarity_matches",
        "similarity_reports",
        "document_chunk_embeddings",
        "similarity_corpus_versions",
    ):
        if connection.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar_one():
            raise RuntimeError("RM-042 schema removal requires an empty development/test database")
    if connection.dialect.name == "postgresql":
        op.execute("DROP TRIGGER similarity_reports_terminal_immutable ON similarity_reports")
        op.execute("DROP FUNCTION protect_terminal_similarity_report")
        op.execute("DROP TRIGGER similarity_matches_append_only ON similarity_matches")
        op.execute("DROP FUNCTION reject_similarity_match_change")
        op.execute(
            "DROP TRIGGER similarity_corpus_versions_immutable ON similarity_corpus_versions"
        )
        op.execute("DROP FUNCTION reject_similarity_corpus_change")
    op.drop_table("similarity_matches")
    op.drop_index("uq_similarity_reports_request_key", table_name="similarity_reports")
    op.drop_index("uq_similarity_reports_initial", table_name="similarity_reports")
    op.drop_index("ix_similarity_reports_version_time", table_name="similarity_reports")
    op.drop_table("similarity_reports")
    op.drop_index("ix_document_chunk_embeddings_run", table_name="document_chunk_embeddings")
    op.drop_table("document_chunk_embeddings")
    op.drop_table("similarity_corpus_versions")
