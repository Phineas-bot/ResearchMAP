"""Audited embargo release for approved publications (RM-071).

Policy §3.3: an embargo is lifted by an audited release that rechecks the record's
current state. The worker sweeps due embargoes every cycle. Each release is its own
transaction, locks the record so a concurrent withdrawal is seen, and is recorded once.
Public reads treat an embargo as lifted only when its release has been recorded.
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, Engine, exists, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.governance_audit.public import record_audit
from app.publication.events import PUBLICATION_EMBARGO_RELEASED, publication_record_changed
from app.publication.tables import (
    publication_embargo_releases,
    publication_records,
    publication_withdrawals,
)
from app.system.work import append_outbox_event

SYSTEM_ACTOR = "system"
MAX_RELEASES_PER_SWEEP = 100


def not_withdrawn() -> ColumnElement[bool]:
    return ~exists(
        select(publication_withdrawals.c.id).where(
            publication_withdrawals.c.publication_record_id == publication_records.c.id
        )
    )


def released() -> ColumnElement[bool]:
    return exists(
        select(publication_embargo_releases.c.id).where(
            publication_embargo_releases.c.publication_record_id == publication_records.c.id
        )
    )


def release_due_embargoes(engine: Engine, *, now: datetime) -> int:
    """Release every due, unwithdrawn embargo. Returns how many were released."""
    with engine.connect() as connection:
        due: list[UUID] = list(
            connection.execute(
                select(publication_records.c.id)
                .where(
                    publication_records.c.embargo_scope != "NONE",
                    publication_records.c.embargo_until <= now,
                    ~released(),
                    not_withdrawn(),
                )
                .order_by(publication_records.c.embargo_until, publication_records.c.id)
                .limit(MAX_RELEASES_PER_SWEEP)
            ).scalars()
        )
    return sum(_release(engine, record_id, now=now) for record_id in due)


def _release(engine: Engine, record_id: UUID, *, now: datetime) -> bool:
    with engine.begin() as connection:
        row = (
            connection.execute(
                select(publication_records)
                .where(
                    publication_records.c.id == record_id,
                    publication_records.c.embargo_scope != "NONE",
                    publication_records.c.embargo_until <= now,
                    not_withdrawn(),
                )
                .with_for_update()
            )
            .mappings()
            .first()
        )
        if row is None:
            return False
        release_id = uuid4()
        inserted = connection.execute(
            postgres_insert(publication_embargo_releases)
            .values(
                id=release_id,
                publication_record_id=record_id,
                embargo_scope=row["embargo_scope"],
                embargo_until=row["embargo_until"],
                released_at=now,
            )
            .on_conflict_do_nothing(
                index_elements=[publication_embargo_releases.c.publication_record_id]
            )
            .returning(publication_embargo_releases.c.id)
        ).scalar_one_or_none()
        if inserted is None:
            return False
        record_audit(
            connection,
            action="publication.embargo_released",
            resource_type="publication_record",
            resource_id=record_id,
            actor_user_id=None,
            actor_role=SYSTEM_ACTOR,
            occurred_at=now,
            details={
                "publication_embargo_release_id": str(release_id),
                "embargo_scope": row["embargo_scope"],
                "embargo_until": row["embargo_until"].isoformat(),
            },
        )
        append_outbox_event(
            connection,
            publication_record_changed(
                record_id,
                event_type=PUBLICATION_EMBARGO_RELEASED,
                actor=SYSTEM_ACTOR,
                correlation_id=uuid4(),
                fact_id=release_id,
            ),
            now=now,
        )
        return True
