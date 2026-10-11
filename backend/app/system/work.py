"""PostgreSQL-backed durable work: transactional outbox and leased background jobs.

PostgreSQL is the only authoritative work state. Domain code appends outbox events
inside its own transaction; the worker relays committed events to idempotent
handlers and runs leased jobs whose terminal effects commit together with the
job's completion under a lease-token check.
"""

import logging
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    Column,
    Connection,
    DateTime,
    Engine,
    Index,
    Integer,
    String,
    Table,
    Uuid,
    and_,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.system.database import metadata
from app.system.observability import correlation_scope

LOGGER = logging.getLogger(__name__)


_JSON = JSON().with_variant(JSONB(), "postgresql")
_TIMESTAMP = DateTime(timezone=True)

background_jobs = Table(
    "background_jobs",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("kind", String(100), nullable=False),
    Column("payload", _JSON, nullable=False),
    Column("idempotency_key", String(200), nullable=False, unique=True),
    Column("correlation_id", Uuid(), nullable=False, index=True),
    Column("status", String(20), nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("max_attempts", Integer, nullable=False),
    Column("available_at", _TIMESTAMP, nullable=False),
    Column("lease_owner", String(200)),
    Column("lease_token", Uuid()),
    Column("lease_expires_at", _TIMESTAMP),
    Column("last_error", String(500)),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("updated_at", _TIMESTAMP, nullable=False),
    Column("completed_at", _TIMESTAMP),
    CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed')", name="status"),
    CheckConstraint("attempts >= 0 AND max_attempts >= 1", name="attempts"),
    Index("ix_background_jobs_claimable", "status", "available_at"),
)

outbox_events = Table(
    "outbox_events",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("event_type", String(100), nullable=False),
    Column("event_version", Integer, nullable=False),
    Column("aggregate_type", String(100), nullable=False),
    Column("aggregate_id", Uuid(), nullable=False),
    Column("actor", String(100), nullable=False),
    Column("correlation_id", Uuid(), nullable=False, index=True),
    Column("causation_id", Uuid()),
    Column("payload", _JSON, nullable=False),
    Column("occurred_at", _TIMESTAMP, nullable=False),
    Column("next_attempt_at", _TIMESTAMP, nullable=False),
    Column("published_at", _TIMESTAMP),
    Column("publish_attempts", Integer, nullable=False),
    Column("last_error", String(500)),
    CheckConstraint("event_version >= 1", name="event_version"),
    Index("ix_outbox_events_pending", "published_at", "next_attempt_at"),
)

stored_objects = Table(
    "stored_objects",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("storage_key", String(64), nullable=False, unique=True),
    Column("sha256", String(64), nullable=False),
    Column("size_bytes", BigInteger, nullable=False),
    Column("media_type", String(100), nullable=False),
    Column("correlation_id", Uuid(), nullable=False, index=True),
    Column("verification_status", String(20), nullable=False),
    Column("verified_at", _TIMESTAMP),
    Column("created_at", _TIMESTAMP, nullable=False),
    CheckConstraint("length(sha256) = 64", name="sha256_length"),
    CheckConstraint("size_bytes >= 0", name="size_bytes"),
    CheckConstraint(
        "verification_status IN ('pending', 'verified', 'mismatch')",
        name="verification_status",
    ),
)

Clock = Callable[[], datetime]
MAX_BACKOFF = timedelta(minutes=5)
BASE_BACKOFF = timedelta(seconds=5)


def utc_now() -> datetime:
    return datetime.now(UTC)


def retry_delay(attempts: int) -> timedelta:
    return min(MAX_BACKOFF, BASE_BACKOFF * (2 ** max(0, attempts - 1)))


def _error_summary(error: BaseException) -> str:
    if isinstance(error, NonRetryableJobError):
        return f"{type(error).__name__}: {error}"[:500]
    return type(error).__name__


class NonRetryableJobError(Exception):
    """A job failure that retrying cannot fix. The message must be safe to persist."""


class JobDeferred(Exception):
    """The job can't run yet (RM-106): run it again later, without using an attempt.

    Like any failure, the attempt's effects roll back. The handler must bound how long it
    keeps deferring, for example from a time it recorded when the work was queued.
    """

    def __init__(self, delay_seconds: float) -> None:
        super().__init__(f"deferred for {delay_seconds:g} seconds")
        self.delay_seconds = delay_seconds


@dataclass(frozen=True, slots=True)
class OutboxMessage:
    event_type: str
    aggregate_type: str
    aggregate_id: UUID
    actor: str
    correlation_id: UUID
    payload: Mapping[str, Any] = field(default_factory=dict[str, Any])
    event_version: int = 1
    causation_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class OutboxEvent:
    id: UUID
    event_type: str
    event_version: int
    aggregate_type: str
    aggregate_id: UUID
    correlation_id: UUID
    payload: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class ClaimedJob:
    id: UUID
    kind: str
    payload: Mapping[str, Any]
    correlation_id: UUID
    attempts: int
    max_attempts: int
    lease_token: UUID


OutboxHandler = Callable[[Connection, OutboxEvent], None]
JobHandler = Callable[[Connection, ClaimedJob], None]


def combine_outbox_handlers(*groups: Mapping[str, OutboxHandler]) -> dict[str, OutboxHandler]:
    """One handler per event type that runs every module's subscriber, in the order given.

    Subscribers share the event's savepoint, so a failure in one retries them all; each
    must be idempotent. A plain dict merge would silently keep only the last subscriber.
    """
    subscribers: dict[str, list[OutboxHandler]] = {}
    for group in groups:
        for event_type, handler in group.items():
            subscribers.setdefault(event_type, []).append(handler)

    def fan_out(handlers: list[OutboxHandler]) -> OutboxHandler:
        def handle(connection: Connection, event: OutboxEvent) -> None:
            for handler in handlers:
                handler(connection, event)

        return handle

    return {
        event_type: handlers[0] if len(handlers) == 1 else fan_out(handlers)
        for event_type, handlers in subscribers.items()
    }


def combine_job_handlers(*groups: Mapping[str, JobHandler]) -> dict[str, JobHandler]:
    """Job kinds have exactly one owner; a duplicate kind is a wiring error."""
    combined: dict[str, JobHandler] = {}
    for group in groups:
        for kind, handler in group.items():
            if kind in combined:
                raise ValueError(f"job kind {kind!r} has more than one handler")
            combined[kind] = handler
    return combined


def append_outbox_event(connection: Connection, message: OutboxMessage, *, now: datetime) -> UUID:
    """Record an event in the caller's transaction so it commits with domain state."""
    event_id = uuid4()
    connection.execute(
        outbox_events.insert().values(
            id=event_id,
            event_type=message.event_type,
            event_version=message.event_version,
            aggregate_type=message.aggregate_type,
            aggregate_id=message.aggregate_id,
            actor=message.actor,
            correlation_id=message.correlation_id,
            causation_id=message.causation_id,
            payload=dict(message.payload),
            occurred_at=now,
            next_attempt_at=now,
            published_at=None,
            publish_attempts=0,
        )
    )
    return event_id


def enqueue_job(
    connection: Connection,
    *,
    kind: str,
    payload: Mapping[str, Any],
    idempotency_key: str,
    correlation_id: UUID,
    now: datetime,
    max_attempts: int = 5,
) -> UUID | None:
    """Queue a job once per idempotency key. Returns None when it already exists."""
    statement = (
        postgres_insert(background_jobs)
        .values(
            id=uuid4(),
            kind=kind,
            payload=dict(payload),
            idempotency_key=idempotency_key,
            correlation_id=correlation_id,
            status="queued",
            attempts=0,
            max_attempts=max_attempts,
            available_at=now,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=[background_jobs.c.idempotency_key])
        .returning(background_jobs.c.id)
    )
    return connection.execute(statement).scalar_one_or_none()


def relay_outbox(
    engine: Engine,
    handlers: Mapping[str, OutboxHandler],
    *,
    now: Clock = utc_now,
    batch_size: int = 20,
) -> int:
    """Deliver committed outbox events to their handlers, one transaction per event."""
    delivered = 0
    for _ in range(batch_size):
        current = now()
        with engine.begin() as connection:
            row = (
                connection.execute(
                    select(outbox_events)
                    .where(
                        outbox_events.c.published_at.is_(None),
                        outbox_events.c.next_attempt_at <= current,
                    )
                    .order_by(outbox_events.c.occurred_at)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
                .mappings()
                .first()
            )
            if row is None:
                return delivered
            event = OutboxEvent(
                id=row["id"],
                event_type=row["event_type"],
                event_version=row["event_version"],
                aggregate_type=row["aggregate_type"],
                aggregate_id=row["aggregate_id"],
                correlation_id=row["correlation_id"],
                payload=row["payload"],
            )
            with correlation_scope(str(event.correlation_id)):
                try:
                    with connection.begin_nested():
                        handler = handlers.get(event.event_type)
                        if handler is not None:
                            handler(connection, event)
                        connection.execute(
                            update(outbox_events)
                            .where(outbox_events.c.id == event.id)
                            .values(published_at=current, last_error=None)
                        )
                except Exception as error:
                    attempts = row["publish_attempts"] + 1
                    connection.execute(
                        update(outbox_events)
                        .where(outbox_events.c.id == event.id)
                        .values(
                            publish_attempts=attempts,
                            next_attempt_at=current + retry_delay(attempts),
                            last_error=_error_summary(error),
                        )
                    )
                    LOGGER.warning(
                        "outbox delivery failed; will retry",
                        extra={
                            "event_id": str(event.id),
                            "event_type": event.event_type,
                            "attempts": attempts,
                            "error_type": type(error).__name__,
                        },
                    )
                    continue
                LOGGER.info(
                    "outbox event delivered",
                    extra={"event_id": str(event.id), "event_type": event.event_type},
                )
        delivered += 1
    return delivered


def claim_job(
    engine: Engine,
    *,
    worker_id: str,
    lease_seconds: float,
    kinds: Collection[str] | None = None,
    now: Clock = utc_now,
) -> ClaimedJob | None:
    """Lease the next eligible job, including running jobs whose lease has expired.

    With ``kinds``, only jobs of those kinds: workers with different roles (RM-106) each
    claim only what they can run, so a job never fails on the wrong worker.
    """
    kind_filter = [] if kinds is None else [background_jobs.c.kind.in_(sorted(kinds))]
    while True:
        current = now()
        with engine.begin() as connection:
            row = (
                connection.execute(
                    select(
                        background_jobs.c.id,
                        background_jobs.c.status,
                        background_jobs.c.attempts,
                        background_jobs.c.max_attempts,
                        background_jobs.c.correlation_id,
                    )
                    .where(
                        or_(
                            and_(
                                background_jobs.c.status == "queued",
                                background_jobs.c.available_at <= current,
                            ),
                            and_(
                                background_jobs.c.status == "running",
                                background_jobs.c.lease_expires_at <= current,
                            ),
                        ),
                        *kind_filter,
                    )
                    .order_by(background_jobs.c.available_at)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            if row["status"] == "running" and row["attempts"] >= row["max_attempts"]:
                connection.execute(
                    update(background_jobs)
                    .where(background_jobs.c.id == row["id"])
                    .values(
                        status="failed",
                        lease_owner=None,
                        lease_token=None,
                        lease_expires_at=None,
                        last_error="lease expired after the final attempt",
                        updated_at=current,
                        completed_at=current,
                    )
                )
                with correlation_scope(str(row["correlation_id"])):
                    LOGGER.error("job failed", extra={"job_id": str(row["id"])})
                continue
            lease_token = uuid4()
            claimed = (
                connection.execute(
                    update(background_jobs)
                    .where(background_jobs.c.id == row["id"])
                    .values(
                        status="running",
                        attempts=background_jobs.c.attempts + 1,
                        lease_owner=worker_id,
                        lease_token=lease_token,
                        lease_expires_at=current + timedelta(seconds=lease_seconds),
                        updated_at=current,
                    )
                    .returning(
                        background_jobs.c.id,
                        background_jobs.c.kind,
                        background_jobs.c.payload,
                        background_jobs.c.correlation_id,
                        background_jobs.c.attempts,
                        background_jobs.c.max_attempts,
                    )
                )
                .mappings()
                .one()
            )
            job = ClaimedJob(
                id=claimed["id"],
                kind=claimed["kind"],
                payload=claimed["payload"],
                correlation_id=claimed["correlation_id"],
                attempts=claimed["attempts"],
                max_attempts=claimed["max_attempts"],
                lease_token=lease_token,
            )
        with correlation_scope(str(job.correlation_id)):
            LOGGER.info(
                "job claimed",
                extra={
                    "job_id": str(job.id),
                    "job_kind": job.kind,
                    "attempt": job.attempts,
                    "worker_id": worker_id,
                },
            )
        return job


def execute_job(
    engine: Engine,
    job: ClaimedJob,
    handlers: Mapping[str, JobHandler],
    *,
    now: Clock = utc_now,
) -> str:
    """Run a claimed job; its effects and completion commit only while the lease is held.

    Returns the resulting status, or ``lease_lost`` when another worker has taken
    over the job and this attempt's effects were discarded.
    """
    with correlation_scope(str(job.correlation_id)):
        log_fields = {"job_id": str(job.id), "job_kind": job.kind, "attempt": job.attempts}
        try:
            with engine.begin() as connection:
                owned = connection.execute(
                    select(background_jobs.c.id)
                    .where(
                        background_jobs.c.id == job.id,
                        background_jobs.c.status == "running",
                        background_jobs.c.lease_token == job.lease_token,
                    )
                    .with_for_update()
                ).first()
                if owned is None:
                    LOGGER.warning("job lease lost; attempt discarded", extra=log_fields)
                    return "lease_lost"
                handler = handlers.get(job.kind)
                if handler is None:
                    raise NonRetryableJobError(f"no handler registered for {job.kind}")
                handler(connection, job)
                current = now()
                connection.execute(
                    update(background_jobs)
                    .where(background_jobs.c.id == job.id)
                    .values(
                        status="succeeded",
                        lease_owner=None,
                        lease_token=None,
                        lease_expires_at=None,
                        last_error=None,
                        updated_at=current,
                        completed_at=current,
                    )
                )
        except Exception as error:
            return _record_failure(engine, job, error, now=now, log_fields=log_fields)
        LOGGER.info("job succeeded", extra=log_fields)
        return "succeeded"


def _record_failure(
    engine: Engine,
    job: ClaimedJob,
    error: Exception,
    *,
    now: Clock,
    log_fields: dict[str, Any],
) -> str:
    current = now()
    deferred = isinstance(error, JobDeferred)
    retryable = not isinstance(error, NonRetryableJobError) and job.attempts < job.max_attempts
    values: dict[str, Any] = {
        "lease_owner": None,
        "lease_token": None,
        "lease_expires_at": None,
        "last_error": _error_summary(error),
        "updated_at": current,
    }
    if deferred:
        assert isinstance(error, JobDeferred)
        values |= {
            "status": "queued",
            "available_at": current + timedelta(seconds=error.delay_seconds),
            "attempts": background_jobs.c.attempts - 1,
            "last_error": None,
        }
    elif retryable:
        values |= {"status": "queued", "available_at": current + retry_delay(job.attempts)}
    else:
        values |= {"status": "failed", "completed_at": current}
    with engine.begin() as connection:
        result = connection.execute(
            update(background_jobs)
            .where(
                background_jobs.c.id == job.id,
                background_jobs.c.status == "running",
                background_jobs.c.lease_token == job.lease_token,
            )
            .values(**values)
        )
    fields = log_fields | {"error_type": type(error).__name__}
    if result.rowcount != 1:
        LOGGER.warning("job lease lost; attempt discarded", extra=fields)
        return "lease_lost"
    if deferred:
        LOGGER.info("job deferred", extra=fields)
        return "deferred"
    if retryable:
        LOGGER.warning("job failed; retry scheduled", extra=fields)
        return "queued"
    LOGGER.error("job failed", extra=fields)
    return "failed"


def run_next_job(
    engine: Engine,
    handlers: Mapping[str, JobHandler],
    *,
    worker_id: str,
    lease_seconds: float,
    now: Clock = utc_now,
) -> str | None:
    job = claim_job(
        engine, worker_id=worker_id, lease_seconds=lease_seconds, kinds=handlers.keys(), now=now
    )
    if job is None:
        return None
    return execute_job(engine, job, handlers, now=now)
