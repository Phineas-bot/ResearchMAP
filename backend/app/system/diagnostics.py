"""Storage diagnostic: the reference durable operation for background work.

Storing a diagnostic document commits its evidence row and outbox event in one
transaction. The relayed event queues one checksum-verification job per stored
object, and the job records its terminal effect exactly once.
"""

import logging
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, Engine, select, update

from app.system.observability import correlation_scope
from app.system.storage import LocalObjectStorage
from app.system.work import (
    ClaimedJob,
    Clock,
    JobHandler,
    OutboxEvent,
    OutboxHandler,
    OutboxMessage,
    append_outbox_event,
    background_jobs,
    enqueue_job,
    outbox_events,
    stored_objects,
    utc_now,
)

LOGGER = logging.getLogger(__name__)

DOCUMENT_STORED = "storage.diagnostic_document_stored"
DOCUMENT_VERIFIED = "storage.diagnostic_document_verified"
VERIFY_DOCUMENT_JOB = "storage.verify_diagnostic_document"
DIAGNOSTIC_MEDIA_TYPE = "text/plain"


def store_diagnostic_document(
    engine: Engine,
    storage: LocalObjectStorage,
    content: bytes,
    *,
    correlation_id: UUID,
    actor: str,
    now: Clock = utc_now,
) -> UUID:
    with correlation_scope(str(correlation_id)):
        stored = storage.put(content)
        object_id = uuid4()
        try:
            with engine.begin() as connection:
                current = now()
                connection.execute(
                    stored_objects.insert().values(
                        id=object_id,
                        storage_key=stored.key,
                        sha256=stored.sha256,
                        size_bytes=stored.size_bytes,
                        media_type=DIAGNOSTIC_MEDIA_TYPE,
                        correlation_id=correlation_id,
                        verification_status="pending",
                        created_at=current,
                    )
                )
                append_outbox_event(
                    connection,
                    OutboxMessage(
                        event_type=DOCUMENT_STORED,
                        aggregate_type="stored_object",
                        aggregate_id=object_id,
                        actor=actor,
                        correlation_id=correlation_id,
                        payload={"stored_object_id": str(object_id)},
                    ),
                    now=current,
                )
        except Exception:
            storage.delete(stored.key)
            raise
        LOGGER.info(
            "diagnostic document stored",
            extra={
                "stored_object_id": str(object_id),
                "storage_key": stored.key,
                "sha256": stored.sha256,
                "size_bytes": stored.size_bytes,
            },
        )
        return object_id


def queue_verification(connection: Connection, event: OutboxEvent) -> None:
    object_id = str(event.payload["stored_object_id"])
    job_id = enqueue_job(
        connection,
        kind=VERIFY_DOCUMENT_JOB,
        payload={"stored_object_id": object_id},
        idempotency_key=f"{VERIFY_DOCUMENT_JOB}:{object_id}",
        correlation_id=event.correlation_id,
        now=utc_now(),
    )
    if job_id is not None:
        LOGGER.info(
            "job queued",
            extra={"job_id": str(job_id), "job_kind": VERIFY_DOCUMENT_JOB},
        )


def build_verification_handler(storage: LocalObjectStorage) -> JobHandler:
    def verify_document(connection: Connection, job: ClaimedJob) -> None:
        object_id = UUID(str(job.payload["stored_object_id"]))
        row = (
            connection.execute(
                select(stored_objects).where(stored_objects.c.id == object_id).with_for_update()
            )
            .mappings()
            .one()
        )
        if row["verification_status"] != "pending":
            return
        observed = storage.checksum(row["storage_key"])
        status = "verified" if observed == row["sha256"] else "mismatch"
        current = utc_now()
        connection.execute(
            update(stored_objects)
            .where(stored_objects.c.id == object_id)
            .values(verification_status=status, verified_at=current)
        )
        append_outbox_event(
            connection,
            OutboxMessage(
                event_type=DOCUMENT_VERIFIED,
                aggregate_type="stored_object",
                aggregate_id=object_id,
                actor="system:worker",
                correlation_id=job.correlation_id,
                causation_id=job.id,
                payload={"stored_object_id": str(object_id), "verification_status": status},
            ),
            now=current,
        )
        log = LOGGER.info if status == "verified" else LOGGER.warning
        log(
            "diagnostic document checksum checked",
            extra={"stored_object_id": str(object_id), "verification_status": status},
        )

    return verify_document


def outbox_handlers() -> dict[str, OutboxHandler]:
    return {DOCUMENT_STORED: queue_verification}


def job_handlers(storage: LocalObjectStorage) -> dict[str, JobHandler]:
    return {VERIFY_DOCUMENT_JOB: build_verification_handler(storage)}


def describe_correlation(connection: Connection, correlation_id: UUID) -> dict[str, Any]:
    """Summarize every durable record for one correlation path, without content."""
    objects = connection.execute(
        select(
            stored_objects.c.id,
            stored_objects.c.storage_key,
            stored_objects.c.sha256,
            stored_objects.c.size_bytes,
            stored_objects.c.verification_status,
            stored_objects.c.verified_at,
        )
        .where(stored_objects.c.correlation_id == correlation_id)
        .order_by(stored_objects.c.created_at)
    ).mappings()
    events = connection.execute(
        select(
            outbox_events.c.id,
            outbox_events.c.event_type,
            outbox_events.c.occurred_at,
            outbox_events.c.published_at,
            outbox_events.c.publish_attempts,
            outbox_events.c.last_error,
        )
        .where(outbox_events.c.correlation_id == correlation_id)
        .order_by(outbox_events.c.occurred_at)
    ).mappings()
    jobs = connection.execute(
        select(
            background_jobs.c.id,
            background_jobs.c.kind,
            background_jobs.c.status,
            background_jobs.c.attempts,
            background_jobs.c.max_attempts,
            background_jobs.c.last_error,
            background_jobs.c.completed_at,
        )
        .where(background_jobs.c.correlation_id == correlation_id)
        .order_by(background_jobs.c.created_at)
    ).mappings()
    return {
        "correlation_id": str(correlation_id),
        "stored_objects": [dict(row) for row in objects],
        "outbox_events": [dict(row) for row in events],
        "jobs": [dict(row) for row in jobs],
    }
