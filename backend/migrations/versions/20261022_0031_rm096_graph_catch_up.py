"""Re-project every work for the rm-096-v1 graph, which adds technologies (RM-096).

Changing the projection version changes every work's digest, but a checkpoint stays
SYNCED until something queues its work again. This queues the worker's catch-up job once,
in plain SQL; the job then queues each work whose graph is out of date. It needs no
manual step and doesn't touch Neo4j itself.

Revision ID: 20261022_0031
Revises: 20261021_0030
"""

import uuid
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "20261022_0031"
down_revision = "20261021_0030"
branch_labels = None
depends_on = None

# Matches app.research_knowledge.graph_state: GRAPH_CATCH_UP_JOB and graph_catch_up_key.
KIND = "catch_up_graph_projection"
KEY = "graph:catch-up:rm-096-v1"

jobs = sa.table(
    "background_jobs",
    sa.column("id", sa.Uuid()),
    sa.column("kind", sa.String()),
    sa.column("payload", sa.JSON()),
    sa.column("idempotency_key", sa.String()),
    sa.column("correlation_id", sa.Uuid()),
    sa.column("status", sa.String()),
    sa.column("attempts", sa.Integer()),
    sa.column("max_attempts", sa.Integer()),
    sa.column("available_at", sa.DateTime(timezone=True)),
    sa.column("created_at", sa.DateTime(timezone=True)),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)


def upgrade() -> None:
    connection = op.get_bind()
    queued = connection.execute(
        sa.select(sa.func.count()).select_from(jobs).where(jobs.c.idempotency_key == KEY)
    ).scalar_one()
    if queued:
        return
    now = datetime.now(UTC)
    connection.execute(
        jobs.insert().values(
            id=uuid.uuid4(),
            kind=KIND,
            payload={"projection_version": "rm-096-v1"},
            idempotency_key=KEY,
            correlation_id=uuid.uuid4(),
            status="queued",
            attempts=0,
            max_attempts=5,
            available_at=now,
            created_at=now,
            updated_at=now,
        )
    )


def downgrade() -> None:
    op.get_bind().execute(sa.delete(jobs).where(jobs.c.idempotency_key == KEY))
