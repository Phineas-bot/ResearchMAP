"""Technologies need no approval: verify those still waiting (RM-101).

Owner decision, 2026-10-08: a technology is verified as soon as a researcher proposes it,
and nobody reviews it. Proposals made before this change would otherwise wait forever, so
each ``UNVERIFIED`` researcher proposal with a recorded proposer becomes ``VERIFIED``, with
that proposer as validator. Unverified entries from any other source were never proposed
by a person, so they stay ``UNVERIFIED`` and out of coverage and the graph; a researcher
who proposes that technology verifies it then. Rejected technologies stay as history.

Each change appends a ``classification.verified`` audit record naming RM-101, and the
graph catch-up job is queued once so the newly verified technologies reach the graph.

The downgrade returns exactly those entries to ``UNVERIFIED``, where nothing has decided
them since, and removes the catch-up job if it has not run.

Revision ID: 20261025_0034
Revises: 20261024_0033
"""

import uuid
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261025_0034"
down_revision = "20261024_0033"
branch_labels = None
depends_on = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
_TIMESTAMP = sa.DateTime(timezone=True)
CHANGE = "RM-101"
# Matches app.research_knowledge.classification.SOURCE_TYPE.
PROPOSAL = "RESEARCHER_PROPOSAL"
# Matches app.research_knowledge.graph_state: GRAPH_CATCH_UP_JOB and graph_catch_up_key.
CATCH_UP_KIND = "catch_up_graph_projection"
CATCH_UP_KEY = "graph:catch-up:rm-101-technologies"

links = sa.table(
    "research_work_technologies",
    sa.column("id", sa.Uuid()),
    sa.column("research_work_id", sa.Uuid()),
    sa.column("technology_id", sa.Uuid()),
    sa.column("source_type", sa.String()),
    sa.column("validation_state", sa.String()),
    sa.column("proposed_by", sa.Uuid()),
    sa.column("validated_by", sa.Uuid()),
    sa.column("validated_at", _TIMESTAMP),
)
technologies = sa.table("technologies", sa.column("id", sa.Uuid()), sa.column("name", sa.String()))
audit_records = sa.table(
    "audit_records",
    sa.column("id", sa.Uuid()),
    sa.column("occurred_at", _TIMESTAMP),
    sa.column("actor_user_id", sa.Uuid()),
    sa.column("actor_role", sa.String()),
    sa.column("action", sa.String()),
    sa.column("resource_type", sa.String()),
    sa.column("resource_id", sa.Uuid()),
    sa.column("details", _JSON),
)
jobs = sa.table(
    "background_jobs",
    sa.column("id", sa.Uuid()),
    sa.column("kind", sa.String()),
    sa.column("payload", _JSON),
    sa.column("idempotency_key", sa.String()),
    sa.column("correlation_id", sa.Uuid()),
    sa.column("status", sa.String()),
    sa.column("attempts", sa.Integer()),
    sa.column("max_attempts", sa.Integer()),
    sa.column("available_at", _TIMESTAMP),
    sa.column("created_at", _TIMESTAMP),
    sa.column("updated_at", _TIMESTAMP),
)


def _audit(
    connection: sa.Connection, now: datetime, action: str, row: Any, before: str, after: str
) -> None:
    connection.execute(
        audit_records.insert().values(
            id=uuid.uuid4(),
            occurred_at=now,
            actor_user_id=None,
            actor_role=None,
            action=action,
            resource_type="research_work_technology",
            resource_id=row.id,
            details={
                "research_work_id": str(row.research_work_id),
                "kind": "technologies",
                "term_id": str(row.technology_id),
                "term_name": row.name,
                "before": before,
                "after": after,
                "change": CHANGE,
            },
        )
    )


def _utc(value: datetime) -> datetime:
    # SQLite returns naive UTC values; PostgreSQL returns aware ones in the session zone.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def upgrade() -> None:
    connection = op.get_bind()
    now = datetime.now(UTC)
    waiting = connection.execute(
        sa.select(links, technologies.c.name)
        .join(technologies, technologies.c.id == links.c.technology_id)
        .where(
            links.c.validation_state == "UNVERIFIED",
            # Only a person's proposal is verified; other sources need one first.
            links.c.source_type == PROPOSAL,
            links.c.proposed_by.is_not(None),
        )
        .order_by(links.c.id)
    ).all()
    for row in waiting:
        connection.execute(
            links.update()
            .where(links.c.id == row.id)
            .values(validation_state="VERIFIED", validated_by=row.proposed_by, validated_at=now)
        )
        _audit(connection, now, "classification.verified", row, "UNVERIFIED", "VERIFIED")
    if waiting:
        connection.execute(
            jobs.insert().values(
                id=uuid.uuid4(),
                kind=CATCH_UP_KIND,
                payload={"reason": CHANGE},
                idempotency_key=CATCH_UP_KEY,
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
    connection = op.get_bind()
    now = datetime.now(UTC)
    verified = connection.execute(
        sa.select(audit_records.c.resource_id, audit_records.c.occurred_at, audit_records.c.details)
        .where(
            audit_records.c.action == "classification.verified",
            audit_records.c.resource_type == "research_work_technology",
        )
        .order_by(audit_records.c.occurred_at)
    ).all()
    for record in verified:
        if record.details.get("change") != CHANGE:
            continue
        row = connection.execute(
            sa.select(links, technologies.c.name)
            .join(technologies, technologies.c.id == links.c.technology_id)
            .where(links.c.id == record.resource_id)
        ).one_or_none()
        # Only entries still as the migration left them; a later decision stands.
        if (
            row is None
            or row.validation_state != "VERIFIED"
            or row.validated_at is None
            or _utc(row.validated_at) != _utc(record.occurred_at)
        ):
            continue
        connection.execute(
            links.update()
            .where(links.c.id == row.id)
            .values(validation_state="UNVERIFIED", validated_by=None, validated_at=None)
        )
        _audit(connection, now, "classification.unverified", row, "VERIFIED", "UNVERIFIED")
    connection.execute(
        sa.delete(jobs).where(jobs.c.idempotency_key == CATCH_UP_KEY, jobs.c.status == "queued")
    )
