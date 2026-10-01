"""Verified institutional graph projection state.

Revision ID: 20261010_0019
Revises: 20261009_0018
"""

import os

import sqlalchemy as sa
from alembic import op

revision = "20261010_0019"
down_revision = "20261009_0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "graph_projection_states",
        sa.Column("research_work_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid()),
        sa.Column("desired_digest", sa.String(64), nullable=False),
        sa.Column("projected_digest", sa.String(64)),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("failure_code", sa.String(50)),
        sa.Column("correlation_id", sa.Uuid(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "length(desired_digest) = 64",
            name=op.f("ck_graph_projection_states_desired_digest"),
        ),
        sa.CheckConstraint(
            "projected_digest IS NULL OR length(projected_digest) = 64",
            name=op.f("ck_graph_projection_states_projected_digest"),
        ),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'PROCESSING', 'SYNCED', 'FAILED')",
            name=op.f("ck_graph_projection_states_status"),
        ),
        sa.CheckConstraint("attempts >= 0", name=op.f("ck_graph_projection_states_attempts")),
        sa.CheckConstraint(
            "(status IN ('QUEUED', 'PROCESSING') AND completed_at IS NULL) OR "
            "(status IN ('SYNCED', 'FAILED') AND completed_at IS NOT NULL)",
            name=op.f("ck_graph_projection_states_terminal_time"),
        ),
        sa.CheckConstraint(
            "status <> 'FAILED' OR failure_code IS NOT NULL",
            name=op.f("ck_graph_projection_states_failed_reason"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["background_jobs.id"],
            name=op.f("fk_graph_projection_states_job_id_background_jobs"),
        ),
        sa.ForeignKeyConstraint(
            ["research_work_id"],
            ["research_works.id"],
            name=op.f("fk_graph_projection_states_research_work_id_research_works"),
        ),
        sa.PrimaryKeyConstraint("research_work_id", name=op.f("pk_graph_projection_states")),
    )
    op.create_index(
        "ix_graph_projection_states_status",
        "graph_projection_states",
        ["status", "requested_at"],
    )


def downgrade() -> None:
    if os.getenv("RESEARCHMAP_ENV", "development") not in {"development", "test"}:
        raise RuntimeError("RM-051 projection-state removal is forbidden in production")
    connection = op.get_bind()
    if connection.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM graph_projection_states)")
    ).scalar_one():
        raise RuntimeError("RM-051 schema removal requires an empty development/test database")
    op.drop_index("ix_graph_projection_states_status", table_name="graph_projection_states")
    op.drop_table("graph_projection_states")
