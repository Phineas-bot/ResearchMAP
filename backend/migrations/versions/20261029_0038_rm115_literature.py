"""Published literature from OpenAlex, searched on the proposal owner's request (RM-115).

- ``literature_searches``: one search of one proposal revision. It records exactly
  what was sent (title and keywords, policy §4.3), the provider and adapter version,
  the requester, and the outcome.
- ``literature_search_results``: the ranked works OpenAlex returned, metadata only.

Both are advisory evidence; the downgrade drops them and every stored search.

Revision ID: 20261029_0038
Revises: 20261028_0037
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261029_0038"
down_revision = "20261028_0037"
branch_labels = None
depends_on = None

_TIMESTAMP = sa.DateTime(timezone=True)
_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "literature_searches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("proposal_version_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("requested_at", _TIMESTAMP, nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(30), nullable=False),
        sa.Column("adapter_version", sa.String(50), nullable=False),
        sa.Column("query_title", sa.Text(), nullable=False),
        sa.Column("query_keywords", _JSON, nullable=False),
        sa.Column("query_text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("failure_kind", sa.String(30)),
        sa.Column("total_results", sa.Integer()),
        sa.Column("completed_at", _TIMESTAMP),
        sa.CheckConstraint(
            "status IN ('queued', 'completed', 'failed')",
            name=op.f("ck_literature_searches_status"),
        ),
        sa.CheckConstraint(
            "failure_kind IS NULL OR failure_kind IN ('unavailable', 'rate_limited', 'rejected')",
            name=op.f("ck_literature_searches_failure_kind"),
        ),
        sa.CheckConstraint(
            "(status = 'failed') = (failure_kind IS NOT NULL)",
            name=op.f("ck_literature_searches_failure_state"),
        ),
        sa.CheckConstraint(
            "(status = 'queued') = (completed_at IS NULL)",
            name=op.f("ck_literature_searches_completion"),
        ),
        sa.ForeignKeyConstraint(
            ["proposal_id"],
            ["research_proposals.id"],
            name=op.f("fk_literature_searches_proposal_id_research_proposals"),
        ),
        sa.ForeignKeyConstraint(
            ["proposal_version_id"],
            ["proposal_versions.id"],
            name=op.f("fk_literature_searches_proposal_version_id_proposal_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["users.id"], name=op.f("fk_literature_searches_requested_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["background_jobs.id"],
            name=op.f("fk_literature_searches_job_id_background_jobs"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_literature_searches")),
    )
    op.create_index(
        "ix_literature_searches_proposal", "literature_searches", ["proposal_id", "requested_at"]
    )
    op.create_index(
        "ix_literature_searches_version",
        "literature_searches",
        ["proposal_version_id", "requested_at"],
    )
    op.create_table(
        "literature_search_results",
        sa.Column("search_id", sa.Uuid(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("provider_work_id", sa.Text(), nullable=False),
        sa.Column("doi", sa.Text()),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("authors", _JSON, nullable=False),
        sa.Column("author_count", sa.Integer(), nullable=False),
        sa.Column("publication_year", sa.Integer()),
        sa.Column("venue", sa.Text()),
        sa.Column("cited_by_count", sa.Integer(), nullable=False),
        sa.Column("open_access_url", sa.Text()),
        sa.Column("landing_url", sa.Text(), nullable=False),
        sa.CheckConstraint("rank >= 1", name=op.f("ck_literature_search_results_rank")),
        sa.ForeignKeyConstraint(
            ["search_id"],
            ["literature_searches.id"],
            name=op.f("fk_literature_search_results_search_id_literature_searches"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("search_id", "rank", name=op.f("pk_literature_search_results")),
    )


def downgrade() -> None:
    op.drop_table("literature_search_results")
    op.drop_index("ix_literature_searches_version", table_name="literature_searches")
    op.drop_index("ix_literature_searches_proposal", table_name="literature_searches")
    op.drop_table("literature_searches")
