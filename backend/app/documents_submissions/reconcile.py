"""Reconcile submission storage with its records (RM-031), as approved on issue #23.

Uploads roll back their files when they fail, but a crash can still leave a file with no
record. This command finds, and with ``--apply`` removes, only files that are safe to
remove, once they are older than ``SUBMISSION_ORPHAN_RETENTION_HOURS``:

- files left in ``incoming/`` by uploads that never finished;
- files in quarantine or the clean area that no version references;
- the quarantine copy of a clean version whose clean copy is present and matches its
  checksum (a promotion interrupted after the move).

It never touches a file a version references in its current area, so an infected
version's quarantined file and every clean version's file stay. It also queues a new
scan for pending versions whose scan job has given up, so they are retried.

    python -m app.documents_submissions.reconcile            # report only
    python -m app.documents_submissions.reconcile --apply    # remove and re-queue
"""

import argparse
import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import Connection, Engine, func, select

from app.documents_submissions.settings import SubmissionSettings
from app.documents_submissions.storage import (
    SubmissionFileStore,
    age_seconds,
    file_sha256,
)
from app.documents_submissions.tables import submission_version_scans, submission_versions
from app.documents_submissions.versions import SCAN_JOB, SCAN_MAX_ATTEMPTS, scan_job_key
from app.identity.public import utc_now
from app.system.database import create_database_engine
from app.system.observability import configure_json_logging
from app.system.settings import RuntimeSettings
from app.system.work import background_jobs, enqueue_job

LOGGER = logging.getLogger("researchmap.submissions.reconcile")


@dataclass(slots=True)
class Report:
    applied: bool
    retention_hours: int
    stale_incoming: int = 0
    unreferenced: int = 0
    promoted_leftovers: int = 0
    rescans: int = 0
    removed_paths: list[str] = field(default_factory=list[str])


def reconcile(
    engine: Engine,
    store: SubmissionFileStore,
    *,
    retention_hours: int,
    apply: bool,
    now: datetime | None = None,
) -> Report:
    report = Report(applied=apply, retention_hours=retention_hours)
    retention = retention_hours * 3600
    current = now or utc_now()

    def remove(path: Path) -> None:
        report.removed_paths.append(path.relative_to(store.root).as_posix())
        if apply:
            path.unlink(missing_ok=True)

    for path, modified in list(store.incoming_files()):
        if age_seconds(modified) > retention:
            report.stale_incoming += 1
            remove(path)

    with engine.connect() as connection:
        known = {
            storage_id: (status, sha256)
            for storage_id, status, sha256 in connection.execute(
                select(
                    submission_versions.c.storage_id,
                    submission_version_scans.c.status,
                    submission_versions.c.sha256,
                ).join(
                    submission_version_scans,
                    submission_version_scans.c.submission_version_id == submission_versions.c.id,
                )
            )
        }
    for stored in list(store.stored_files()):
        if age_seconds(stored.modified_at) <= retention:
            continue
        record = known.get(stored.storage_id)
        if record is None:
            report.unreferenced += 1
            remove(stored.path)
            continue
        status, sha256 = record
        if status == "CLEAN" and stored.area == "quarantine":
            clean = store.path(stored.storage_id, "clean")
            if clean.is_file() and file_sha256(clean) == sha256:
                report.promoted_leftovers += 1
                remove(stored.path)

    with engine.begin() as connection:
        pending = connection.execute(
            select(submission_versions.c.id)
            .join(
                submission_version_scans,
                submission_version_scans.c.submission_version_id == submission_versions.c.id,
            )
            .where(submission_version_scans.c.status == "PENDING_SCAN")
        ).scalars()
        for version_id in list(pending):
            report.rescans += _requeue(connection, version_id, apply=apply, now=current)
    LOGGER.info("submission storage reconciled", extra={"report": asdict(report)})
    return report


def _requeue(connection: Connection, version_id: UUID, *, apply: bool, now: datetime) -> int:
    """Queue another scan when every scan job for this version has failed."""
    base = scan_job_key(version_id)
    jobs = list(
        connection.execute(
            select(background_jobs.c.status).where(
                background_jobs.c.kind == SCAN_JOB,
                func.split_part(background_jobs.c.idempotency_key, "#", 1) == base,
            )
        ).scalars()
    )
    if jobs and all(status == "failed" for status in jobs):
        if apply:
            enqueue_job(
                connection,
                kind=SCAN_JOB,
                payload={"submission_version_id": str(version_id)},
                idempotency_key=f"{base}#{len(jobs)}",
                correlation_id=version_id,
                now=now,
                max_attempts=SCAN_MAX_ATTEMPTS,
            )
        return 1
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Reconcile submission storage with its records.")
    parser.add_argument("--apply", action="store_true", help="remove files and re-queue scans")
    arguments = parser.parse_args()
    configure_json_logging("INFO")
    runtime = RuntimeSettings.from_environment()
    settings = SubmissionSettings.from_environment()
    engine = create_database_engine(runtime.database_url)
    try:
        report = reconcile(
            engine,
            SubmissionFileStore(Path(runtime.document_storage_path)),
            retention_hours=settings.orphan_retention_hours,
            apply=arguments.apply,
        )
    finally:
        engine.dispose()
    print(json.dumps(asdict(report), indent=2))


if __name__ == "__main__":
    main()
