"""Advisory, evidence-linked AI assistance reports.

Revision ID: 20261016_0025
Revises: 20261015_0024
"""

import os

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261016_0025"
down_revision = "20261015_0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    json_type = postgresql.JSONB() if op.get_bind().dialect.name == "postgresql" else sa.JSON()
    op.create_table(
        "ai_assistance_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("unavailable_reason", sa.String(40)),
        sa.Column("research_work_id", sa.Uuid(), nullable=False),
        sa.Column("submission_version_id", sa.Uuid(), nullable=False),
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("processing_run_id", sa.Uuid()),
        sa.Column("compared_version_id", sa.Uuid()),
        sa.Column("compared_processing_run_id", sa.Uuid()),
        sa.Column("related_work_id", sa.Uuid()),
        sa.Column("related_version_id", sa.Uuid()),
        sa.Column("source_digests", json_type),
        sa.Column("visibility", sa.String(20), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("taxonomy_digest", sa.String(64)),
        sa.Column("passages_used", sa.Integer()),
        sa.Column("passages_total", sa.Integer()),
        sa.Column("claims", json_type, nullable=False),
        sa.Column("provenance", json_type),
        sa.Column("limitations", json_type, nullable=False),
        sa.CheckConstraint(
            "task IN ('SUMMARY', 'METADATA', 'RESEARCH_AREAS', 'VERSION_CHANGES', 'RELATED_WORK')",
            name=op.f("ck_ai_assistance_reports_task"),
        ),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'COMPLETE', 'UNAVAILABLE', 'NO_CHANGES')",
            name=op.f("ck_ai_assistance_reports_status"),
        ),
        sa.CheckConstraint(
            "visibility IN ('VERSION', 'REQUESTER')",
            name=op.f("ck_ai_assistance_reports_visibility"),
        ),
        sa.CheckConstraint(
            "(status = 'QUEUED') = (completed_at IS NULL)"
            " AND (status = 'UNAVAILABLE') = (unavailable_reason IS NOT NULL)",
            name=op.f("ck_ai_assistance_reports_completion"),
        ),
        sa.CheckConstraint(
            "(task = 'RELATED_WORK') = (related_work_id IS NOT NULL AND visibility = 'REQUESTER')",
            name=op.f("ck_ai_assistance_reports_related_work_private"),
        ),
        sa.CheckConstraint(
            "(task = 'VERSION_CHANGES') = (compared_version_id IS NOT NULL)",
            name=op.f("ck_ai_assistance_reports_compared_version"),
        ),
        sa.ForeignKeyConstraint(
            ["research_work_id"],
            ["research_works.id"],
            name=op.f("fk_ai_assistance_reports_research_work_id_research_works"),
        ),
        sa.ForeignKeyConstraint(
            ["submission_version_id"],
            ["submission_versions.id"],
            name=op.f("fk_ai_assistance_reports_submission_version_id_submission_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"],
            ["submissions.id"],
            name=op.f("fk_ai_assistance_reports_submission_id_submissions"),
        ),
        sa.ForeignKeyConstraint(
            ["processing_run_id"],
            ["document_processing_runs.id"],
            name=op.f("fk_ai_assistance_reports_processing_run_id_document_processing_runs"),
        ),
        sa.ForeignKeyConstraint(
            ["compared_version_id"],
            ["submission_versions.id"],
            name=op.f("fk_ai_assistance_reports_compared_version_id_submission_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["compared_processing_run_id"],
            ["document_processing_runs.id"],
            name=op.f(
                "fk_ai_assistance_reports_compared_processing_run_id_document_processing_runs"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["related_work_id"],
            ["research_works.id"],
            name=op.f("fk_ai_assistance_reports_related_work_id_research_works"),
        ),
        sa.ForeignKeyConstraint(
            ["related_version_id"],
            ["submission_versions.id"],
            name=op.f("fk_ai_assistance_reports_related_version_id_submission_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["users.id"], name=op.f("fk_ai_assistance_reports_requested_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_assistance_reports")),
        sa.UniqueConstraint(
            "requested_by",
            "idempotency_key",
            name=op.f("uq_ai_assistance_reports_requested_by_idempotency_key"),
        ),
    )
    op.create_index(
        "ix_ai_assistance_reports_version",
        "ai_assistance_reports",
        ["submission_version_id", "requested_at"],
    )
    op.create_index(
        "ix_ai_assistance_reports_work",
        "ai_assistance_reports",
        ["research_work_id", "requested_by", "requested_at"],
    )
    op.create_index("ix_ai_assistance_reports_completed", "ai_assistance_reports", ["completed_at"])


def downgrade() -> None:
    if os.getenv("RESEARCHMAP_ENV", "development") not in {"development", "test"}:
        raise RuntimeError("RM-081 assistance history removal is forbidden in production")
    connection = op.get_bind()
    if connection.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM ai_assistance_reports)")
    ).scalar_one():
        raise RuntimeError("RM-081 schema removal requires an empty development/test database")
    op.drop_index("ix_ai_assistance_reports_completed", table_name="ai_assistance_reports")
    op.drop_index("ix_ai_assistance_reports_work", table_name="ai_assistance_reports")
    op.drop_index("ix_ai_assistance_reports_version", table_name="ai_assistance_reports")
    op.drop_table("ai_assistance_reports")
