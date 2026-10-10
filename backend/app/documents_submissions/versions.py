"""Immutable submission versions (RM-031), as approved on issue #23.

Uploading
- The lead researcher and active co-researchers upload while acting as researchers, and
  only while the requirement is open. Each accepted file becomes the next version.
- The order of checks: a hidden work or submission is ``not_found``; then an idempotent
  retry or a reused key; then ``forbidden`` for anyone but a participant acting as a
  researcher; then the requirement's state, the uploader's hourly limit and the work's
  storage quota. These run before the body is read and again, under a lock on the work's
  submissions, before the version is recorded.
- The same content is never accepted twice for one requirement.

Seeing and downloading
- Participants acting as researchers see every version. Everyone else who can see the
  work sees a version only once a submission transition has bound it: before that, it
  does not exist for them.
- Only a version whose malware scan was clean can be downloaded or submitted.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import ceil
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, Select, func, select
from sqlalchemy.exc import IntegrityError

from app.documents_submissions.events import (
    submission_version_submitted,
    submission_version_uploaded,
)
from app.documents_submissions.requirements import (
    SubmissionStatus,
    deliverables,
    deliverables_at,
    submission_work,
)
from app.documents_submissions.settings import SubmissionSettings
from app.documents_submissions.tables import (
    submission_bindings,
    submission_version_scans,
    submission_versions,
    submissions,
)
from app.governance_audit.public import record_audit
from app.identity.public import Principal
from app.research_lifecycle.contracts import SubmissionStep
from app.research_lifecycle.public import (
    WorkAccess,
    WorkflowProgress,
    work_access,
    workflow_progress,
)
from app.system.observability import current_correlation_id
from app.system.work import append_outbox_event, background_jobs

ScanStatus = Literal["PENDING_SCAN", "CLEAN", "INFECTED"]
SCAN_JOB = "documents_submissions.scan_version"
# About four hours of retries at the capped five-minute backoff.
SCAN_MAX_ATTEMPTS = 50
RATE_WINDOW = timedelta(hours=1)


class SubmissionRuleError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = dict(details or {})


def not_found() -> SubmissionRuleError:
    return SubmissionRuleError(404, "not_found", "Resource not found.")


def _key_reused() -> SubmissionRuleError:
    return SubmissionRuleError(
        409,
        "idempotency_key_reused",
        "This idempotency key was already used for a different request.",
    )


@dataclass(frozen=True, slots=True)
class Version:
    id: UUID
    submission_id: UUID
    research_work_id: UUID
    version_number: int
    storage_id: str
    original_filename: str
    media_type: str
    size_bytes: int
    sha256: str
    uploaded_by: UUID
    uploaded_at: datetime
    scan_status: ScanStatus
    scanned_at: datetime | None
    # A submission transition bound this version.
    submitted: bool


def scan_job_key(version_id: UUID) -> str:
    return f"submission-scan:{version_id}"


def _versions() -> Select[Any]:
    return (
        select(
            submission_versions,
            submissions.c.research_work_id,
            submission_version_scans.c.status.label("scan_status"),
            submission_version_scans.c.scanned_at,
        )
        .join(submissions, submissions.c.id == submission_versions.c.submission_id)
        .join(
            submission_version_scans,
            submission_version_scans.c.submission_version_id == submission_versions.c.id,
        )
    )


def _bound_ids(connection: Connection, version_ids: Iterable[UUID]) -> set[UUID]:
    ids = list(version_ids)
    if not ids:
        return set()
    return set(
        connection.execute(
            select(submission_bindings.c.submission_version_id).where(
                submission_bindings.c.submission_version_id.in_(ids)
            )
        ).scalars()
    )


def _version(row: RowMapping, bound: set[UUID]) -> Version:
    return Version(
        id=row["id"],
        submission_id=row["submission_id"],
        research_work_id=row["research_work_id"],
        version_number=row["version_number"],
        storage_id=row["storage_id"],
        original_filename=row["original_filename"],
        media_type=row["media_type"],
        size_bytes=row["size_bytes"],
        sha256=row["sha256"],
        uploaded_by=row["uploaded_by"],
        uploaded_at=row["uploaded_at"],
        scan_status=cast(ScanStatus, row["scan_status"]),
        scanned_at=row["scanned_at"],
        submitted=row["id"] in bound,
    )


def _load(connection: Connection, statement: Select[Any]) -> list[Version]:
    rows = list(connection.execute(statement).mappings())
    bound = _bound_ids(connection, (row["id"] for row in rows))
    return [_version(row, bound) for row in rows]


def get_version(connection: Connection, version_id: UUID) -> Version | None:
    found = _load(connection, _versions().where(submission_versions.c.id == version_id))
    return found[0] if found else None


def can_see(access: WorkAccess, version: Version) -> bool:
    """Participants see drafts; everyone else sees only submitted versions."""
    return access.as_participant or version.submitted


def versions_of(
    connection: Connection, access: WorkAccess, submission_ids: Iterable[UUID]
) -> dict[UUID, list[Version]]:
    """Each submission's versions this viewer may see, newest first."""
    ids = list(submission_ids)
    found: dict[UUID, list[Version]] = {submission_id: [] for submission_id in ids}
    if not ids:
        return found
    statement = _versions().where(submission_versions.c.submission_id.in_(ids))
    for version in _load(
        connection, statement.order_by(submission_versions.c.version_number.desc())
    ):
        if can_see(access, version):
            found[version.submission_id].append(version)
    return found


def scan_unavailable(connection: Connection, versions: Iterable[Version]) -> set[UUID]:
    """Pending versions whose scan has failed at least once, so they read "Scan unavailable".

    The scan job retries with backoff; the reconciliation command queues a new job once
    those retries are exhausted.
    """
    pending = {
        scan_job_key(item.id): item.id for item in versions if item.scan_status == "PENDING_SCAN"
    }
    if not pending:
        return set()
    failing: set[UUID] = set()
    rows = connection.execute(
        select(
            background_jobs.c.idempotency_key,
            background_jobs.c.status,
            background_jobs.c.last_error,
        )
        .where(
            background_jobs.c.kind == SCAN_JOB,
            func.split_part(background_jobs.c.idempotency_key, "#", 1).in_(list(pending)),
        )
        .order_by(background_jobs.c.created_at)
    )
    latest: dict[UUID, tuple[str, str | None]] = {}
    for key, status, last_error in rows:
        latest[pending[key.split("#")[0]]] = (status, last_error)
    for version_id, (status, last_error) in latest.items():
        if status == "failed" or last_error is not None:
            failing.add(version_id)
    return failing


def submission_access(
    connection: Connection, principal: Principal, submission_id: UUID, *, now: datetime
) -> WorkAccess:
    research_work_id = submission_work(connection, submission_id)
    if research_work_id is None:
        raise not_found()
    access = work_access(connection, principal, research_work_id, now=now)
    if access is None:
        raise not_found()
    return access


def status_of(connection: Connection, access: WorkAccess, submission_id: UUID) -> SubmissionStatus:
    found = deliverables(connection, access.research_work_id)
    return next(item for item in found.items if item.id == submission_id)


def _keyed(connection: Connection, principal: Principal, key: str) -> Version | None:
    found = _load(
        connection,
        _versions().where(
            submission_versions.c.uploaded_by == principal.user_id,
            submission_versions.c.idempotency_key == key,
        ),
    )
    return found[0] if found else None


def _usage(connection: Connection, research_work_id: UUID) -> int:
    return connection.execute(
        select(func.coalesce(func.sum(submission_versions.c.size_bytes), 0))
        .join(submissions, submissions.c.id == submission_versions.c.submission_id)
        .where(submissions.c.research_work_id == research_work_id)
    ).scalar_one()


def _check_limits(
    connection: Connection,
    principal: Principal,
    access: WorkAccess,
    submission_id: UUID,
    *,
    size: int,
    settings: SubmissionSettings,
    now: datetime,
) -> None:
    if not access.as_participant:
        raise SubmissionRuleError(
            403,
            "upload_not_permitted",
            "Only the researchers taking part in this work can upload its files.",
        )
    if not status_of(connection, access, submission_id).is_open:
        raise SubmissionRuleError(
            409,
            "submission_not_open",
            "This deliverable isn't open for uploads at the current stage.",
        )
    window_start = now - RATE_WINDOW
    recent = list(
        connection.execute(
            select(submission_versions.c.uploaded_at)
            .where(
                submission_versions.c.uploaded_by == principal.user_id,
                submission_versions.c.uploaded_at > window_start,
            )
            .order_by(submission_versions.c.uploaded_at)
        ).scalars()
    )
    if len(recent) >= settings.uploads_per_hour:
        retry_after = max(1, ceil((recent[0] + RATE_WINDOW - now).total_seconds()))
        raise SubmissionRuleError(
            429,
            "upload_rate_limited",
            f"You've uploaded {settings.uploads_per_hour} files in the last hour. Try again later.",
            details={"retry_after_seconds": retry_after},
        )
    if _usage(connection, access.research_work_id) + size > settings.work_quota_bytes:
        raise SubmissionRuleError(
            409,
            "storage_quota_exceeded",
            "This research work has used its file storage allowance. "
            "Ask your department coordinator for help.",
        )


@dataclass(frozen=True, slots=True)
class UploadTarget:
    access: WorkAccess
    # The key was used before for this submission: whether it is a true retry is known
    # only once the body's checksum is.
    replay: bool


def check_upload(
    connection: Connection,
    principal: Principal,
    submission_id: UUID,
    *,
    idempotency_key: str,
    declared_size: int,
    settings: SubmissionSettings,
    now: datetime,
) -> UploadTarget:
    """Everything that can be refused before the body is read."""
    access = submission_access(connection, principal, submission_id, now=now)
    keyed = _keyed(connection, principal, idempotency_key)
    if keyed is not None:
        if keyed.submission_id != submission_id:
            raise _key_reused()
        return UploadTarget(access=access, replay=True)
    _check_limits(
        connection,
        principal,
        access,
        submission_id,
        size=declared_size,
        settings=settings,
        now=now,
    )
    return UploadTarget(access=access, replay=False)


def _correlation_id(fallback: UUID) -> UUID:
    current = current_correlation_id()
    return UUID(current) if current is not None else fallback


def record_version(
    connection: Connection,
    principal: Principal,
    submission_id: UUID,
    *,
    storage_id: str,
    sha256: str,
    size: int,
    filename: str,
    media_type: str,
    idempotency_key: str,
    settings: SubmissionSettings,
    now: datetime,
    place_file: Callable[[], object],
) -> tuple[Version, bool]:
    """Record the next version, or return the one this key recorded.

    ``place_file`` moves the received file into quarantine under ``storage_id``; it runs
    only once every check has passed, inside this transaction.
    """
    research_work_id = submission_work(connection, submission_id)
    if research_work_id is None:
        raise not_found()
    # Uploads to one work queue here, so numbers, quota and duplicates are decided in turn.
    connection.execute(
        select(submissions.c.id)
        .where(submissions.c.research_work_id == research_work_id)
        .order_by(submissions.c.id)
        .with_for_update()
    ).all()
    access = submission_access(connection, principal, submission_id, now=now)
    keyed = _keyed(connection, principal, idempotency_key)
    if keyed is not None:
        if keyed.submission_id == submission_id and keyed.sha256 == sha256:
            return keyed, False
        raise _key_reused()
    _check_limits(
        connection, principal, access, submission_id, size=size, settings=settings, now=now
    )
    duplicate = connection.execute(
        select(submission_versions.c.version_number).where(
            submission_versions.c.submission_id == submission_id,
            submission_versions.c.sha256 == sha256,
        )
    ).scalar_one_or_none()
    if duplicate is not None:
        raise SubmissionRuleError(
            409,
            "duplicate_version",
            f"This file is identical to version {duplicate}. Upload a changed file.",
            details={"version_number": duplicate},
        )
    number = (
        connection.execute(
            select(func.coalesce(func.max(submission_versions.c.version_number), 0)).where(
                submission_versions.c.submission_id == submission_id
            )
        ).scalar_one()
        + 1
    )
    version_id = uuid4()
    try:
        with connection.begin_nested():
            connection.execute(
                submission_versions.insert().values(
                    id=version_id,
                    submission_id=submission_id,
                    version_number=number,
                    storage_id=storage_id,
                    original_filename=filename,
                    media_type=media_type,
                    size_bytes=size,
                    sha256=sha256,
                    uploaded_by=principal.user_id,
                    uploaded_at=now,
                    idempotency_key=idempotency_key,
                )
            )
    except IntegrityError as error:
        # The lock makes this unreachable in practice; the constraints decide regardless.
        raise SubmissionRuleError(
            409,
            "version_conflict",
            "Another upload to this deliverable finished first. Check the versions and try again.",
        ) from error
    connection.execute(
        submission_version_scans.insert().values(
            submission_version_id=version_id, status="PENDING_SCAN"
        )
    )
    place_file()
    actor_role = None if principal.active_role is None else principal.active_role.role_code
    record_audit(
        connection,
        action="submission_version.uploaded",
        resource_type="submission_version",
        resource_id=version_id,
        actor_user_id=principal.user_id,
        actor_role=actor_role,
        occurred_at=now,
        details={
            "research_work_id": str(research_work_id),
            "submission_id": str(submission_id),
            "version_number": number,
            "media_type": media_type,
            "size_bytes": size,
            "sha256": sha256,
        },
    )
    append_outbox_event(
        connection,
        submission_version_uploaded(
            version_id=version_id,
            submission_id=submission_id,
            research_work_id=research_work_id,
            version_number=number,
            actor_user_id=principal.user_id,
            uploaded_at=now,
            correlation_id=_correlation_id(version_id),
        ),
        now=now,
    )
    version = get_version(connection, version_id)
    assert version is not None
    return version, True


def visible_version(
    connection: Connection, principal: Principal, version_id: UUID, *, now: datetime
) -> tuple[Version, WorkAccess]:
    version = get_version(connection, version_id)
    if version is None:
        raise not_found()
    access = work_access(connection, principal, version.research_work_id, now=now)
    if access is None or not can_see(access, version):
        raise not_found()
    return version, access


def record_download(
    connection: Connection,
    principal: Principal,
    version: Version,
    access: WorkAccess,
    *,
    now: datetime,
    viewed: bool = False,
) -> None:
    """Refuse anything but a clean file, then audit the download or in-browser view."""
    verb = "opened" if viewed else "downloaded"
    if version.scan_status != "CLEAN":
        raise SubmissionRuleError(
            409,
            "version_not_available",
            f"This version hasn't passed its malware scan, so it can't be {verb}."
            if version.scan_status == "PENDING_SCAN"
            else f"This version was rejected by the malware scan and can't be {verb}.",
        )
    record_audit(
        connection,
        action="submission_version.viewed" if viewed else "submission_version.downloaded",
        resource_type="submission_version",
        resource_id=version.id,
        actor_user_id=principal.user_id,
        actor_role=None if principal.active_role is None else principal.active_role.role_code,
        occurred_at=now,
        details={
            "research_work_id": str(version.research_work_id),
            "submission_id": str(version.submission_id),
            "version_number": version.version_number,
            "audience": access.audience,
        },
    )


@dataclass(frozen=True, slots=True)
class Binding:
    submission_id: UUID
    submission_version_id: UUID
    workflow_revision: int
    action: str
    bound_at: datetime


def binding_at(connection: Connection, research_work_id: UUID, revision: int) -> Binding | None:
    row = (
        connection.execute(
            select(submission_bindings).where(
                submission_bindings.c.research_work_id == research_work_id,
                submission_bindings.c.workflow_revision == revision,
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    return Binding(
        submission_id=row["submission_id"],
        submission_version_id=row["submission_version_id"],
        workflow_revision=row["workflow_revision"],
        action=row["action"],
        bound_at=row["bound_at"],
    )


def _before(progress: WorkflowProgress, step: SubmissionStep) -> WorkflowProgress:
    """The progress as it stood before this step, which is the latest one recorded."""
    latest = progress.steps[-1]
    assert latest.action == step.action and latest.to_stage == step.to_stage
    return WorkflowProgress(
        template_id=progress.template_id,
        current_stage=step.from_stage,
        stage_names=progress.stage_names,
        steps=progress.steps[:-1],
    )


def bind_version(
    connection: Connection,
    *,
    submission_id: UUID,
    submission_version_id: UUID,
    step: SubmissionStep,
) -> UUID:
    """Bind the exact version a submission transition submits, in its transaction.

    The deliverable must be the one open before the step, and the version one of its
    clean versions from the current round. Any refusal rolls back the step too.
    """
    connection.execute(
        select(submissions.c.id)
        .where(submissions.c.research_work_id == step.research_work_id)
        .order_by(submissions.c.id)
        .with_for_update()
    ).all()
    progress = workflow_progress(connection, step.research_work_id)
    assert progress is not None
    before = deliverables_at(connection, step.research_work_id, _before(progress, step))
    status = next((item for item in before.items if item.id == submission_id), None)
    if status is None:
        raise not_found()
    if not status.is_open:
        raise SubmissionRuleError(
            409,
            "submission_not_open",
            "This step submits a different deliverable.",
        )
    version = get_version(connection, submission_version_id)
    if version is None or version.submission_id != submission_id:
        raise SubmissionRuleError(
            422,
            "submission_invalid",
            "Choose a version of this deliverable.",
            details={
                "field_errors": [
                    {
                        "field": "submission_version_id",
                        "message": "Choose a version of this deliverable.",
                    }
                ]
            },
        )
    if version.scan_status != "CLEAN":
        raise SubmissionRuleError(
            409,
            "version_not_clean",
            "This version hasn't passed its malware scan yet."
            if version.scan_status == "PENDING_SCAN"
            else "This version was rejected by the malware scan. Upload a new file.",
        )
    assert status.opened_at is not None
    if version.uploaded_at < status.opened_at:
        raise SubmissionRuleError(
            409,
            "version_from_earlier_round",
            "This version was uploaded before the current round. Upload the corrected file.",
        )
    connection.execute(
        submission_bindings.insert().values(
            id=uuid4(),
            research_work_id=step.research_work_id,
            submission_id=submission_id,
            submission_version_id=version.id,
            workflow_revision=step.revision,
            action=step.action,
            bound_by=step.actor_user_id,
            bound_at=step.occurred_at,
        )
    )
    # A processed version's metadata candidates now replace older undecided submitted ones
    # (RM-033). Imported here: metadata builds on this module.
    from app.documents_submissions.metadata import supersede_for_submitted_version

    supersede_for_submitted_version(connection, version.id, step.occurred_at)
    record_audit(
        connection,
        action="submission_version.submitted",
        resource_type="submission_version",
        resource_id=version.id,
        actor_user_id=step.actor_user_id,
        actor_role=step.actor_role,
        occurred_at=step.occurred_at,
        details={
            "research_work_id": str(step.research_work_id),
            "submission_id": str(submission_id),
            "version_number": version.version_number,
            "sha256": version.sha256,
            "action": step.action,
            "workflow_revision": step.revision,
        },
    )
    append_outbox_event(
        connection,
        submission_version_submitted(
            version_id=version.id,
            submission_id=submission_id,
            research_work_id=step.research_work_id,
            version_number=version.version_number,
            action=step.action,
            workflow_revision=step.revision,
            actor_user_id=step.actor_user_id,
            submitted_at=step.occurred_at,
            correlation_id=_correlation_id(version.id),
        ),
        now=step.occurred_at,
    )
    return version.id
