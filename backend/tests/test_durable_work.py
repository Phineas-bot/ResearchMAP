import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, Engine, func, select

from app.schema import metadata
from app.system import diagnostics
from app.system.devtools import run as run_devtools
from app.system.diagnostics import (
    DOCUMENT_VERIFIED,
    VERIFY_DOCUMENT_JOB,
    describe_correlation,
    job_handlers,
    outbox_handlers,
    store_diagnostic_document,
)
from app.system.observability import CorrelationIdFilter
from app.system.storage import LocalObjectStorage
from app.system.work import (
    ClaimedJob,
    JobHandler,
    OutboxEvent,
    background_jobs,
    claim_job,
    execute_job,
    outbox_events,
    relay_outbox,
    run_next_job,
    stored_objects,
    utc_now,
)

pytestmark = pytest.mark.postgres


class Clock:
    def __init__(self) -> None:
        self.current = utc_now()

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **delta: float) -> None:
        self.current += timedelta(**delta)


def count(engine: Engine, table: Any, *conditions: Any) -> int:
    with engine.connect() as connection:
        return connection.execute(
            select(func.count()).select_from(table).where(*conditions)
        ).scalar_one()


def seed(engine: Engine, storage: LocalObjectStorage, correlation_id: UUID | None = None) -> UUID:
    return store_diagnostic_document(
        engine,
        storage,
        b"ResearchMAP storage diagnostic",
        correlation_id=correlation_id or uuid4(),
        actor="test",
    )


def test_schema_matches_the_migrated_database(database: Engine) -> None:
    with database.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), metadata)

    assert differences == []


def test_domain_state_and_outbox_event_commit_together(database: Engine, tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path)

    object_id = seed(database, storage)

    assert count(database, stored_objects, stored_objects.c.id == object_id) == 1
    assert count(database, outbox_events, outbox_events.c.aggregate_id == object_id) == 1


def test_failed_outbox_write_rolls_back_domain_state_and_content(
    database: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = LocalObjectStorage(tmp_path)

    def failing_append(*_args: object, **_kwargs: object) -> UUID:
        raise RuntimeError("outbox unavailable")

    monkeypatch.setattr(diagnostics, "append_outbox_event", failing_append)

    with pytest.raises(RuntimeError):
        seed(database, storage)

    assert count(database, stored_objects) == 0
    assert count(database, outbox_events) == 0
    assert [path for path in tmp_path.rglob("*") if path.is_file()] == []


def test_relaying_the_same_event_twice_queues_one_job(database: Engine, tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path)
    object_id = seed(database, storage)
    with database.connect() as connection:
        event = connection.execute(select(outbox_events)).mappings().one()

    assert relay_outbox(database, outbox_handlers()) == 1
    with database.begin() as connection:
        diagnostics.queue_verification(
            connection,
            OutboxEvent(
                id=event["id"],
                event_type=event["event_type"],
                event_version=event["event_version"],
                aggregate_type=event["aggregate_type"],
                aggregate_id=event["aggregate_id"],
                correlation_id=event["correlation_id"],
                payload=event["payload"],
            ),
        )

    assert count(database, background_jobs) == 1
    assert (
        count(
            database,
            background_jobs,
            background_jobs.c.idempotency_key == f"{VERIFY_DOCUMENT_JOB}:{object_id}",
        )
        == 1
    )


def test_worker_restart_resumes_expired_work_without_duplicate_effects(
    database: Engine, tmp_path: Path
) -> None:
    storage = LocalObjectStorage(tmp_path)
    object_id = seed(database, storage)
    relay_outbox(database, outbox_handlers())
    clock = Clock()
    handlers = job_handlers(storage)

    crashed = claim_job(database, worker_id="worker-a", lease_seconds=30, now=clock)
    assert crashed is not None
    assert claim_job(database, worker_id="worker-b", lease_seconds=30, now=clock) is None

    clock.advance(seconds=31)
    resumed = claim_job(database, worker_id="worker-b", lease_seconds=30, now=clock)
    assert resumed is not None
    assert resumed.id == crashed.id
    assert resumed.attempts == 2

    assert execute_job(database, resumed, handlers, now=clock) == "succeeded"
    assert execute_job(database, crashed, handlers, now=clock) == "lease_lost"

    with database.connect() as connection:
        verified = connection.execute(
            select(stored_objects.c.verification_status).where(stored_objects.c.id == object_id)
        ).scalar_one()
    assert verified == "verified"
    assert count(database, outbox_events, outbox_events.c.event_type == DOCUMENT_VERIFIED) == 1
    assert count(database, background_jobs, background_jobs.c.status == "succeeded") == 1


def test_transient_failures_retry_with_backoff_then_succeed(
    database: Engine, tmp_path: Path
) -> None:
    storage = LocalObjectStorage(tmp_path)
    seed(database, storage)
    relay_outbox(database, outbox_handlers())
    clock = Clock()
    verify = job_handlers(storage)[VERIFY_DOCUMENT_JOB]
    calls: list[int] = []

    def flaky(connection: Connection, job: ClaimedJob) -> None:
        calls.append(job.attempts)
        if len(calls) == 1:
            raise ConnectionError("temporary storage outage")
        verify(connection, job)

    handlers: dict[str, JobHandler] = {VERIFY_DOCUMENT_JOB: flaky}
    run: Callable[[], str | None] = lambda: run_next_job(  # noqa: E731
        database, handlers, worker_id="worker", lease_seconds=30, now=clock
    )

    assert run() == "queued"
    with database.connect() as connection:
        job = connection.execute(select(background_jobs)).mappings().one()
    assert job["last_error"] == "ConnectionError"
    assert job["available_at"] > clock.current
    assert run() is None

    clock.advance(seconds=5)
    assert run() == "succeeded"
    assert calls == [1, 2]


def test_jobs_stop_retrying_after_max_attempts(database: Engine, tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path)
    seed(database, storage)
    relay_outbox(database, outbox_handlers())
    clock = Clock()

    def broken(_connection: Connection, _job: ClaimedJob) -> None:
        raise OSError("disk unavailable")

    outcomes: list[str | None] = []
    for _ in range(5):
        outcomes.append(
            run_next_job(
                database,
                {VERIFY_DOCUMENT_JOB: broken},
                worker_id="worker",
                lease_seconds=30,
                now=clock,
            )
        )
        clock.advance(minutes=10)

    assert outcomes == ["queued", "queued", "queued", "queued", "failed"]
    assert run_next_job(database, {}, worker_id="worker", lease_seconds=30, now=clock) is None


def test_checksum_mismatch_is_recorded_as_evidence(database: Engine, tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path)
    object_id = seed(database, storage)
    with database.connect() as connection:
        key = connection.execute(
            select(stored_objects.c.storage_key).where(stored_objects.c.id == object_id)
        ).scalar_one()
    (tmp_path / key).write_bytes(b"tampered")
    relay_outbox(database, outbox_handlers())

    outcome = run_next_job(database, job_handlers(storage), worker_id="worker", lease_seconds=30)

    assert outcome == "succeeded"
    with database.connect() as connection:
        status = connection.execute(
            select(stored_objects.c.verification_status).where(stored_objects.c.id == object_id)
        ).scalar_one()
    assert status == "mismatch"


def test_one_correlation_path_spans_request_logs_and_status(
    database: Engine,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    storage = LocalObjectStorage(tmp_path)
    correlation_id = uuid4()
    caplog.set_level(logging.INFO, logger="app.system")
    caplog.handler.addFilter(CorrelationIdFilter())

    seed(database, storage, correlation_id)
    relay_outbox(database, outbox_handlers())
    run_next_job(database, job_handlers(storage), worker_id="worker", lease_seconds=30)

    path = [
        record.getMessage()
        for record in caplog.records
        if getattr(record, "correlation_id", None) == str(correlation_id)
    ]
    assert path == [
        "diagnostic document stored",
        "job queued",
        "outbox event delivered",
        "job claimed",
        "diagnostic document checksum checked",
        "job succeeded",
    ]

    with database.connect() as connection:
        status = describe_correlation(connection, correlation_id)
    assert [row["verification_status"] for row in status["stored_objects"]] == ["verified"]
    assert [row["status"] for row in status["jobs"]] == ["succeeded"]
    assert {row["event_type"] for row in status["outbox_events"]} == {
        diagnostics.DOCUMENT_STORED,
        DOCUMENT_VERIFIED,
    }


def test_development_reset_clears_work_state_and_objects(
    database: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    storage = LocalObjectStorage(tmp_path)
    seed(database, storage)
    relay_outbox(database, outbox_handlers())
    environ = {
        "RESEARCHMAP_ENV": "test",
        "DATABASE_URL": str(database.url.render_as_string(hide_password=False)).replace(
            "postgresql+psycopg://", "postgresql://"
        ),
        "DOCUMENT_STORAGE_PATH": str(tmp_path),
    }

    assert run_devtools(["reset", "--confirm"], environ) == 0

    assert '"stored_objects": 1' in capsys.readouterr().out
    assert count(database, stored_objects) == 0
    assert count(database, background_jobs) == 0
    assert count(database, outbox_events) == 0
    assert storage.purge() == 0
