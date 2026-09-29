"""Metadata candidates, human decisions and validated submission metadata.

Adds the candidates extracted from COMPLETE processing runs, their supersessions, the one
human decision each may receive, and the append-only validated metadata per submission and
field (RM-033, issue #25).

Revision ID: 20261005_0014
Revises: 20261004_0013
Create Date: 2026-10-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261005_0014"
down_revision: str | None = "20261004_0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TIMESTAMP = sa.DateTime(timezone=True)
JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
METADATA_FIELDS = ("TITLE", "ABSTRACT", "KEYWORDS")
EXTRACTION_OUTCOMES = ("FOUND", "NOT_FOUND")
CANDIDATE_CONFIDENCES = ("LABELED", "POSITIONAL", "NOT_APPLICABLE")
METADATA_DECISIONS = ("ACCEPT", "CORRECT", "REJECT")

IMMUTABLE = (
    ("metadata_candidates_immutable", "metadata_candidates", "metadata candidates"),
    (
        "metadata_candidate_supersessions_immutable",
        "metadata_candidate_supersessions",
        "metadata candidate supersessions",
    ),
    ("metadata_decisions_immutable", "metadata_decisions", "metadata decisions"),
    (
        "validated_submission_metadata_immutable",
        "validated_submission_metadata",
        "validated submission metadata revisions",
    ),
)


def upgrade() -> None:
    op.create_table(
        "metadata_candidates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "processing_run_id",
            sa.Uuid(),
            sa.ForeignKey("document_processing_runs.id"),
            nullable=False,
        ),
        sa.Column(
            "submission_version_id",
            sa.Uuid(),
            sa.ForeignKey("submission_versions.id"),
            nullable=False,
        ),
        sa.Column("submission_id", sa.Uuid(), sa.ForeignKey("submissions.id"), nullable=False),
        sa.Column(
            "research_work_id", sa.Uuid(), sa.ForeignKey("research_works.id"), nullable=False
        ),
        sa.Column("field", sa.String(20), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("confidence", sa.String(20), nullable=False),
        sa.Column("extracted_value", sa.Text()),
        sa.Column("normalized_keywords", JSON),
        sa.Column("page_number", sa.Integer()),
        sa.Column("start_offset", sa.Integer()),
        sa.Column("end_offset", sa.Integer()),
        sa.Column("extractor_name", sa.String(100), nullable=False),
        sa.Column("extractor_version", sa.String(100), nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.UniqueConstraint("processing_run_id", "field"),
        sa.CheckConstraint(f"field IN {METADATA_FIELDS!r}", name="field"),
        sa.CheckConstraint(f"outcome IN {EXTRACTION_OUTCOMES!r}", name="outcome"),
        sa.CheckConstraint(f"confidence IN {CANDIDATE_CONFIDENCES!r}", name="confidence"),
        sa.CheckConstraint(
            "(outcome = 'FOUND' AND confidence <> 'NOT_APPLICABLE' AND extracted_value IS NOT NULL"
            " AND start_offset IS NOT NULL AND end_offset IS NOT NULL)"
            " OR (outcome = 'NOT_FOUND' AND confidence = 'NOT_APPLICABLE'"
            " AND extracted_value IS NULL AND start_offset IS NULL AND end_offset IS NULL"
            " AND page_number IS NULL)",
            name="outcome_evidence",
        ),
        sa.CheckConstraint(
            "start_offset IS NULL OR (start_offset >= 0 AND end_offset > start_offset)",
            name="span",
        ),
        sa.CheckConstraint("page_number IS NULL OR page_number >= 1", name="page"),
        sa.CheckConstraint(
            "(field = 'KEYWORDS' AND outcome = 'FOUND') = (normalized_keywords IS NOT NULL)",
            name="keywords",
        ),
    )
    op.create_index(
        "ix_metadata_candidates_submission_field",
        "metadata_candidates",
        ["submission_id", "field"],
    )
    op.create_table(
        "metadata_candidate_supersessions",
        sa.Column(
            "candidate_id",
            sa.Uuid(),
            sa.ForeignKey("metadata_candidates.id"),
            primary_key=True,
        ),
        sa.Column(
            "superseded_by_candidate_id",
            sa.Uuid(),
            sa.ForeignKey("metadata_candidates.id"),
            nullable=False,
        ),
        sa.Column("superseded_at", TIMESTAMP, nullable=False),
        sa.CheckConstraint("candidate_id <> superseded_by_candidate_id", name="distinct"),
    )
    op.create_table(
        "metadata_decisions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "candidate_id",
            sa.Uuid(),
            sa.ForeignKey("metadata_candidates.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("corrected_value", sa.Text()),
        sa.Column("corrected_keywords", JSON),
        sa.Column("rationale", sa.Text()),
        sa.Column("decided_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("decided_as", sa.String(50)),
        sa.Column("decided_at", TIMESTAMP, nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.UniqueConstraint("decided_by", "idempotency_key"),
        sa.CheckConstraint(f"decision IN {METADATA_DECISIONS!r}", name="decision"),
        sa.CheckConstraint(
            "decision <> 'REJECT'"
            " OR (rationale IS NOT NULL AND length(rationale) BETWEEN 10 AND 2000)",
            name="rejection",
        ),
        sa.CheckConstraint(
            "decision = 'CORRECT' OR (corrected_value IS NULL AND corrected_keywords IS NULL)",
            name="correction",
        ),
        sa.CheckConstraint(
            "decision <> 'CORRECT' OR corrected_value IS NOT NULL"
            " OR corrected_keywords IS NOT NULL",
            name="corrected",
        ),
    )
    op.create_table(
        "validated_submission_metadata",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("submission_id", sa.Uuid(), sa.ForeignKey("submissions.id"), nullable=False),
        sa.Column(
            "research_work_id", sa.Uuid(), sa.ForeignKey("research_works.id"), nullable=False
        ),
        sa.Column("field", sa.String(20), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("value", sa.Text()),
        sa.Column("normalized_keywords", JSON),
        sa.Column(
            "source_candidate_id",
            sa.Uuid(),
            sa.ForeignKey("metadata_candidates.id"),
            nullable=False,
        ),
        sa.Column(
            "decision_id",
            sa.Uuid(),
            sa.ForeignKey("metadata_decisions.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("validated_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("validated_at", TIMESTAMP, nullable=False),
        sa.UniqueConstraint("submission_id", "field", "revision"),
        sa.CheckConstraint(f"field IN {METADATA_FIELDS!r}", name="field"),
        sa.CheckConstraint("revision >= 1", name="revision"),
        sa.CheckConstraint(
            "(field = 'KEYWORDS' AND normalized_keywords IS NOT NULL AND value IS NULL)"
            " OR (field <> 'KEYWORDS' AND value IS NOT NULL AND normalized_keywords IS NULL)",
            name="value_shape",
        ),
    )
    if op.get_bind().dialect.name == "postgresql":
        for name, table, label in IMMUTABLE:
            op.execute(
                f"CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$"
                f" BEGIN RAISE EXCEPTION '{label} are immutable'; END; $$"
            )
            op.execute(
                f"CREATE TRIGGER {name} BEFORE UPDATE OR DELETE ON {table}"
                f" FOR EACH ROW EXECUTE FUNCTION {name}()"
            )


def downgrade() -> None:
    connection = op.get_bind()
    # Decisions and validated values are human records: never discard them silently.
    decided = connection.execute(sa.text("SELECT count(*) FROM metadata_decisions")).scalar_one()
    if decided:
        raise RuntimeError(f"Refusing to downgrade: {decided} metadata decisions would be lost.")
    if connection.dialect.name == "postgresql":
        for name, table, _label in reversed(IMMUTABLE):
            op.execute(f"DROP TRIGGER {name} ON {table}")
            op.execute(f"DROP FUNCTION {name}()")
    op.drop_table("validated_submission_metadata")
    op.drop_table("metadata_decisions")
    op.drop_table("metadata_candidate_supersessions")
    op.drop_index("ix_metadata_candidates_submission_field", table_name="metadata_candidates")
    op.drop_table("metadata_candidates")
