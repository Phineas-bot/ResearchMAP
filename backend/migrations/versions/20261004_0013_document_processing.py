"""Traceable immutable document processing runs and derived artifacts.

Revision ID: 20261004_0013
Revises: 20261003_0012
Create Date: 2026-10-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261004_0013"
down_revision: str | None = "20261003_0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TIMESTAMP = sa.DateTime(timezone=True)
JSON = postgresql.JSONB(astext_type=sa.Text())
PROCESSING_STATUSES = ("QUEUED", "PROCESSING", "COMPLETE", "PARTIAL", "FAILED")


def upgrade() -> None:
    op.create_table(
        "document_processing_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "submission_version_id",
            sa.Uuid(),
            sa.ForeignKey("submission_versions.id"),
            nullable=False,
        ),
        sa.Column("retry_of_run_id", sa.Uuid(), sa.ForeignKey("document_processing_runs.id")),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("background_jobs.id"), unique=True),
        sa.Column("requested_by", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("idempotency_key", sa.String(100)),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("processor_name", sa.String(100)),
        sa.Column("processor_version", sa.String(100)),
        sa.Column("configuration", JSON, nullable=False),
        sa.Column("configuration_sha256", sa.String(64), nullable=False),
        sa.Column("warnings", JSON, nullable=False),
        sa.Column("failure_code", sa.String(100)),
        sa.Column("failure_retryable", sa.Boolean(), nullable=False),
        sa.Column("text_sha256", sa.String(64)),
        sa.Column("page_count", sa.Integer()),
        sa.Column("character_count", sa.Integer()),
        sa.Column("section_count", sa.Integer()),
        sa.Column("reference_count", sa.Integer()),
        sa.Column("chunk_count", sa.Integer()),
        sa.Column("active_for_retrieval", sa.Boolean(), nullable=False),
        sa.Column("queued_at", TIMESTAMP, nullable=False),
        sa.Column("started_at", TIMESTAMP),
        sa.Column("completed_at", TIMESTAMP),
        sa.CheckConstraint(f"status IN {PROCESSING_STATUSES!r}", name="status"),
        sa.CheckConstraint("length(source_sha256) = 64", name="source_sha256"),
        sa.CheckConstraint("length(configuration_sha256) = 64", name="configuration_sha256"),
        sa.CheckConstraint(
            "(retry_of_run_id IS NULL AND requested_by IS NULL AND idempotency_key IS NULL) OR "
            "(retry_of_run_id IS NOT NULL AND requested_by IS NOT NULL "
            "AND idempotency_key IS NOT NULL)",
            name="retry_request",
        ),
        sa.CheckConstraint(
            "(status IN ('QUEUED', 'PROCESSING') AND completed_at IS NULL) OR "
            "(status IN ('COMPLETE', 'PARTIAL', 'FAILED') AND completed_at IS NOT NULL)",
            name="terminal_time",
        ),
        sa.CheckConstraint("(status = 'COMPLETE') = active_for_retrieval", name="active_complete"),
        sa.CheckConstraint("status <> 'FAILED' OR failure_code IS NOT NULL", name="failed_reason"),
        sa.CheckConstraint(
            "status NOT IN ('COMPLETE', 'PARTIAL') OR "
            "(text_sha256 IS NOT NULL AND character_count IS NOT NULL "
            "AND chunk_count IS NOT NULL)",
            name="artifact_summary",
        ),
    )
    op.create_index(
        "uq_document_processing_initial_run",
        "document_processing_runs",
        ["submission_version_id"],
        unique=True,
        postgresql_where=sa.text("retry_of_run_id IS NULL"),
    )
    op.create_index(
        "uq_document_processing_retry_key",
        "document_processing_runs",
        ["requested_by", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("requested_by IS NOT NULL"),
    )
    op.create_index(
        "ix_document_processing_version_time",
        "document_processing_runs",
        ["submission_version_id", "queued_at"],
    )
    op.create_table(
        "document_processing_texts",
        sa.Column(
            "processing_run_id",
            sa.Uuid(),
            sa.ForeignKey("document_processing_runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("normalized_text", sa.Text(), nullable=False),
    )
    for table_name, value_column in (
        ("extracted_sections", sa.Column("title", sa.String(300), nullable=False)),
        ("extracted_references", sa.Column("reference_text", sa.Text(), nullable=False)),
    ):
        op.create_table(
            table_name,
            sa.Column(
                "processing_run_id",
                sa.Uuid(),
                sa.ForeignKey("document_processing_runs.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column("ordinal", sa.Integer(), primary_key=True),
            value_column,
            sa.Column("page_number", sa.Integer()),
            sa.Column("start_offset", sa.Integer(), nullable=False),
            sa.Column("end_offset", sa.Integer(), nullable=False),
            sa.Column("validation_state", sa.String(20), nullable=False),
            sa.CheckConstraint("ordinal >= 1", name="ordinal"),
            sa.CheckConstraint("start_offset >= 0 AND end_offset > start_offset", name="span"),
            sa.CheckConstraint("page_number IS NULL OR page_number >= 1", name="page"),
            sa.CheckConstraint("validation_state = 'UNVERIFIED'", name="validation_state"),
        )
    op.create_table(
        "document_chunks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "processing_run_id",
            sa.Uuid(),
            sa.ForeignKey("document_processing_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "submission_version_id",
            sa.Uuid(),
            sa.ForeignKey("submission_versions.id"),
            nullable=False,
        ),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_sha256", sa.String(64), nullable=False),
        sa.Column("source_kind", sa.String(30), nullable=False),
        sa.Column("page_number", sa.Integer()),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.Column("chunking_version", sa.String(50), nullable=False),
        sa.Column("active_for_retrieval", sa.Boolean(), nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.UniqueConstraint("processing_run_id", "ordinal"),
        sa.CheckConstraint("ordinal >= 1", name="ordinal"),
        sa.CheckConstraint("length(text_sha256) = 64", name="text_sha256"),
        sa.CheckConstraint("source_kind IN ('pdf_page', 'docx_character')", name="source_kind"),
        sa.CheckConstraint("start_offset >= 0 AND end_offset > start_offset", name="span"),
        sa.CheckConstraint(
            "(source_kind = 'pdf_page' AND page_number IS NOT NULL AND page_number >= 1) OR "
            "(source_kind = 'docx_character' AND page_number IS NULL)",
            name="coordinates",
        ),
    )
    op.create_index(
        "ix_document_chunks_version_active",
        "document_chunks",
        ["submission_version_id", "active_for_retrieval"],
    )

    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "CREATE FUNCTION document_processing_runs_terminal_immutable() RETURNS trigger "
            "LANGUAGE plpgsql AS $$ BEGIN "
            "IF OLD.status IN ('COMPLETE', 'PARTIAL', 'FAILED') THEN "
            "RAISE EXCEPTION 'terminal document processing runs are immutable'; END IF; "
            "IF TG_OP = 'UPDATE' AND OLD.status = 'QUEUED' "
            "AND NEW.status NOT IN ('QUEUED', 'PROCESSING') THEN "
            "RAISE EXCEPTION 'invalid document processing lifecycle transition'; END IF; "
            "IF TG_OP = 'UPDATE' AND OLD.status = 'PROCESSING' "
            "AND NEW.status NOT IN ('PROCESSING', 'COMPLETE', 'PARTIAL', 'FAILED') THEN "
            "RAISE EXCEPTION 'invalid document processing lifecycle transition'; END IF; "
            "IF TG_OP = 'DELETE' THEN RETURN OLD; END IF; RETURN NEW; END; $$"
        )
        op.execute(
            "CREATE TRIGGER document_processing_runs_terminal_immutable BEFORE UPDATE OR DELETE "
            "ON document_processing_runs FOR EACH ROW "
            "EXECUTE FUNCTION document_processing_runs_terminal_immutable()"
        )
        op.execute(
            "CREATE FUNCTION document_processing_artifacts_terminal_immutable() RETURNS trigger "
            "LANGUAGE plpgsql AS $$ DECLARE run_id uuid; run_status text; BEGIN "
            "IF TG_OP = 'INSERT' THEN run_id := NEW.processing_run_id; "
            "ELSIF TG_OP = 'UPDATE' THEN "
            "IF NEW.processing_run_id <> OLD.processing_run_id THEN "
            "RAISE EXCEPTION 'document processing artifact ownership is immutable'; END IF; "
            "run_id := OLD.processing_run_id; ELSE run_id := OLD.processing_run_id; END IF; "
            "SELECT status INTO run_status FROM document_processing_runs WHERE id = run_id; "
            "IF run_status IN ('COMPLETE', 'PARTIAL', 'FAILED') THEN "
            "RAISE EXCEPTION 'terminal document processing artifacts are immutable'; END IF; "
            "IF TG_OP = 'DELETE' THEN RETURN OLD; END IF; RETURN NEW; END; $$"
        )
        for table_name in (
            "document_processing_texts",
            "extracted_sections",
            "extracted_references",
            "document_chunks",
        ):
            op.execute(
                f"CREATE TRIGGER {table_name}_terminal_immutable BEFORE INSERT OR UPDATE OR DELETE "
                f"ON {table_name} FOR EACH ROW "
                "EXECUTE FUNCTION document_processing_artifacts_terminal_immutable()"
            )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for table_name in (
            "document_processing_texts",
            "extracted_sections",
            "extracted_references",
            "document_chunks",
        ):
            op.execute(f"DROP TRIGGER {table_name}_terminal_immutable ON {table_name}")
        op.execute("DROP FUNCTION document_processing_artifacts_terminal_immutable()")
        op.execute(
            "DROP TRIGGER document_processing_runs_terminal_immutable ON document_processing_runs"
        )
        op.execute("DROP FUNCTION document_processing_runs_terminal_immutable()")
    # RM-032 data is rebuildable. The authoritative source version, clean evidence and
    # upload audit trail are deliberately outside this rollback boundary.
    op.drop_index("ix_document_chunks_version_active", table_name="document_chunks")
    op.drop_table("document_chunks")
    op.drop_table("extracted_references")
    op.drop_table("extracted_sections")
    op.drop_table("document_processing_texts")
    op.drop_index("ix_document_processing_version_time", table_name="document_processing_runs")
    op.drop_index("uq_document_processing_retry_key", table_name="document_processing_runs")
    op.drop_index("uq_document_processing_initial_run", table_name="document_processing_runs")
    op.drop_table("document_processing_runs")
