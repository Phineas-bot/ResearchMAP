"""Examiners' questions about the thesis version they review (RM-119, ADR-020).

``thesis_questions``: one question about the exact version a review case examines, its
status, the statements of the answer, the passages they cite (stored chunks with pages)
and the retrieval and model provenance. Only the person who asked reads them.

Revision ID: 20261031_0040
Revises: 20261030_0039
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261031_0040"
down_revision = "20261030_0039"
branch_labels = None
depends_on = None

_TIMESTAMP = sa.DateTime(timezone=True)
_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "thesis_questions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("review_case_id", sa.Uuid(), nullable=False),
        sa.Column("research_work_id", sa.Uuid(), nullable=False),
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("submission_version_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("asked_by", sa.Uuid(), nullable=False),
        sa.Column("asked_at", _TIMESTAMP, nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("statements", _JSON, nullable=False),
        sa.Column("passages", _JSON, nullable=False),
        sa.Column("provenance", _JSON, nullable=False),
        sa.Column("completed_at", _TIMESTAMP),
        sa.CheckConstraint(
            "status IN ('queued', 'answered', 'not_found', 'declined', 'unavailable')",
            name=op.f("ck_thesis_questions_status"),
        ),
        sa.CheckConstraint(
            "(status = 'queued') = (completed_at IS NULL)",
            name=op.f("ck_thesis_questions_completion"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_thesis_questions")),
    )
    op.create_index(
        "ix_thesis_questions_asker",
        "thesis_questions",
        ["asked_by", "research_work_id", "asked_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_thesis_questions_asker", table_name="thesis_questions")
    op.drop_table("thesis_questions")
