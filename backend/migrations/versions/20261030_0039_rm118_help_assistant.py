"""The help assistant's answer cache and hourly ask log (RM-118, ADR-020).

- ``help_answers``: answers to questions about the user guide, keyed by a digest of the
  normalised question, the guide version and the prompt. No question text is stored.
- ``help_questions``: who asked when, for the 20-an-hour limit, kept for a day.

Both hold derived, short-lived data; the downgrade drops them.

Revision ID: 20261030_0039
Revises: 20261029_0038
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261030_0039"
down_revision = "20261029_0038"
branch_labels = None
depends_on = None

_TIMESTAMP = sa.DateTime(timezone=True)
_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "help_answers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("question_sha256", sa.String(64), nullable=False),
        sa.Column("guide_version", sa.String(16), nullable=False),
        sa.Column("prompt_sha256", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("section_ids", _JSON, nullable=False),
        sa.Column("provider", sa.String(100), nullable=False),
        sa.Column("model", sa.String(200), nullable=False),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.CheckConstraint(
            "kind IN ('answer', 'not_covered', 'about_account')", name=op.f("ck_help_answers_kind")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_help_answers")),
        sa.UniqueConstraint(
            "question_sha256",
            "guide_version",
            "prompt_sha256",
            name=op.f("uq_help_answers_question_sha256_guide_version_prompt_sha256"),
        ),
    )
    op.create_table(
        "help_questions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("asked_at", _TIMESTAMP, nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('answered', 'cached', 'unavailable')",
            name=op.f("ck_help_questions_outcome"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_help_questions")),
    )
    op.create_index("ix_help_questions_user", "help_questions", ["user_id", "asked_at"])


def downgrade() -> None:
    op.drop_index("ix_help_questions_user", table_name="help_questions")
    op.drop_table("help_questions")
    op.drop_table("help_answers")
