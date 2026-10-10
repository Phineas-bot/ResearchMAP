"""Submissions and their immutable versions (RM-030, RM-031).

Uploads stream (see ``upload_stream``): nothing is read from the body until the caller is
known to be allowed to upload, and the file is refused as soon as it passes the size
limit. Downloads are authorized and checked against the recorded checksum every time,
and served only as attachments.
"""

import base64
import logging
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import Connection, Engine
from starlette.concurrency import run_in_threadpool

from app.documents_submissions.metadata_routes import router as metadata_router
from app.documents_submissions.requirements import RequirementState, SubmissionStatus, deliverables
from app.documents_submissions.routes import EngineDependency, IdempotencyKey, PersonView, Viewer
from app.documents_submissions.settings import FileKind, SubmissionSettings
from app.documents_submissions.storage import (
    SubmissionFileStore,
    TooLarge,
    file_sha256,
    new_storage_id,
    read_chunks,
)
from app.documents_submissions.upload_stream import (
    ENVELOPE_BYTES,
    ReceivedUpload,
    UploadMalformed,
    receive_upload,
)
from app.documents_submissions.validation import (
    PDF_TYPE,
    AcceptedFile,
    FileRejected,
    validate_upload,
)
from app.documents_submissions.versions import (
    ScanStatus,
    SubmissionRuleError,
    UploadTarget,
    Version,
    check_upload,
    not_found,
    record_download,
    record_version,
    scan_unavailable,
    submission_access,
    versions_of,
    visible_version,
)
from app.identity.public import Principal, display_names, utc_now
from app.research_lifecycle.public import WorkAccess, work_access
from app.system.problems import ApplicationProblem

LOGGER = logging.getLogger(__name__)
router = APIRouter()


def _settings(request: Request) -> SubmissionSettings:
    return request.app.state.submission_settings


def _store(request: Request) -> SubmissionFileStore:
    return request.app.state.submission_store


Settings = Annotated[SubmissionSettings, Depends(_settings)]
Store = Annotated[SubmissionFileStore, Depends(_store)]


class RequirementView(BaseModel):
    code: str
    label: str


class StageView(BaseModel):
    code: str
    name: str


class VersionView(BaseModel):
    id: UUID
    submission_id: UUID
    version_number: int
    original_filename: str
    media_type: str
    size_bytes: int
    # The full SHA-256 of the stored bytes, as 64 hexadecimal characters.
    sha256: str
    uploaded_by: PersonView
    uploaded_at: datetime
    scan_status: ScanStatus
    # Still pending, and the scanner has failed at least once; it keeps retrying.
    scan_unavailable: bool
    # A submission transition bound this exact version.
    submitted: bool
    # Clean, so the caller may download it.
    can_download: bool


class SubmissionView(BaseModel):
    id: UUID
    research_work_id: UUID
    requirement: RequirementView
    stage: StageView
    state: RequirementState
    # When it was last submitted.
    submitted_at: datetime | None
    # The review stage whose correction request reopened it.
    corrections_from: str | None
    # The deliverable the researcher should work on next.
    is_next: bool
    # Whether the caller may upload a version now.
    can_upload: bool
    # The version the latest submission transition bound. Null for work submitted before
    # files existed.
    submitted_version_id: UUID | None
    # While open, for participants: the newest clean version of the current round, which
    # a submission step would submit. Earlier rounds' versions can't be submitted again.
    submittable_version_id: UUID | None
    # The versions the caller may see, newest first.
    versions: list[VersionView]


class UploadPolicyView(BaseModel):
    max_bytes: int
    allowed_types: list[FileKind]


class SubmissionList(BaseModel):
    # False until the worker has created the work's submissions.
    prepared: bool
    items: list[SubmissionView]
    upload_policy: UploadPolicyView


def _problem(error: SubmissionRuleError | FileRejected) -> ApplicationProblem:
    if isinstance(error, FileRejected):
        return ApplicationProblem(
            error.status,
            error.code,
            error.message,
            {"field_errors": [{"field": "file", "message": error.message}]},
        )
    return ApplicationProblem(error.status, error.code, error.message, error.details)


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except SubmissionRuleError as error:
        raise _problem(error) from error


def _version_views(connection: Connection, versions: list[Version]) -> list[VersionView]:
    names = display_names(connection, {item.uploaded_by for item in versions})
    failing = scan_unavailable(connection, versions)
    return [
        VersionView(
            id=item.id,
            submission_id=item.submission_id,
            version_number=item.version_number,
            original_filename=item.original_filename,
            media_type=item.media_type,
            size_bytes=item.size_bytes,
            sha256=item.sha256,
            uploaded_by=PersonView(
                id=item.uploaded_by, display_name=names.get(item.uploaded_by, "")
            ),
            uploaded_at=item.uploaded_at,
            scan_status=item.scan_status,
            scan_unavailable=item.id in failing,
            submitted=item.submitted,
            can_download=item.scan_status == "CLEAN",
        )
        for item in versions
    ]


def _submission_views(
    connection: Connection, access: WorkAccess, items: tuple[SubmissionStatus, ...]
) -> list[SubmissionView]:
    found = versions_of(connection, access, (item.id for item in items))
    views = {
        view.id: view
        for view in _version_views(
            connection, [version for versions in found.values() for version in versions]
        )
    }
    return [
        SubmissionView(
            id=item.id,
            research_work_id=item.research_work_id,
            requirement=RequirementView(code=item.requirement.code, label=item.requirement.label),
            stage=StageView(code=item.requirement.stage_code, name=item.stage_name),
            state=item.state,
            submitted_at=item.submitted_at,
            corrections_from=item.corrections_from,
            is_next=item.is_next,
            can_upload=access.as_participant and item.is_open,
            submitted_version_id=item.submitted_version_id,
            submittable_version_id=_submittable(item, found[item.id]),
            versions=[views[version.id] for version in found[item.id]],
        )
        for item in items
    ]


def _submittable(item: SubmissionStatus, versions: list[Version]) -> UUID | None:
    """The newest clean version uploaded since the open requirement's round began."""
    opened_at = item.opened_at
    if opened_at is None:
        return None
    return next(
        (
            version.id
            for version in versions
            if version.scan_status == "CLEAN" and version.uploaded_at >= opened_at
        ),
        None,
    )


def _policy(settings: SubmissionSettings) -> UploadPolicyView:
    return UploadPolicyView(
        max_bytes=settings.max_bytes, allowed_types=list(settings.allowed_kinds)
    )


@router.get("/research-works/{research_work_id}/submissions", response_model=SubmissionList)
def submissions_route(
    research_work_id: UUID, principal: Viewer, engine: EngineDependency, settings: Settings
) -> SubmissionList:
    """The submissions the work's pinned workflow requires, with their states and versions."""
    with _transaction(engine, write=False) as connection:
        access = work_access(connection, principal, research_work_id, now=utc_now())
        if access is None:
            raise not_found()
        found = deliverables(connection, research_work_id)
        return SubmissionList(
            prepared=found.prepared,
            items=_submission_views(connection, access, found.items),
            upload_policy=_policy(settings),
        )


@router.get("/submissions/{submission_id}", response_model=SubmissionView)
def submission_route(
    submission_id: UUID, principal: Viewer, engine: EngineDependency
) -> SubmissionView:
    """One submission, its state and the versions the caller may see."""
    with _transaction(engine, write=False) as connection:
        access = submission_access(connection, principal, submission_id, now=utc_now())
        found = deliverables(connection, access.research_work_id)
        item = next(item for item in found.items if item.id == submission_id)
        [view] = _submission_views(connection, access, (item,))
        return view


@router.get("/submission-versions/{version_id}", response_model=VersionView)
def version_route(version_id: UUID, principal: Viewer, engine: EngineDependency) -> VersionView:
    """One version's record, for whoever may see it."""
    with _transaction(engine, write=False) as connection:
        version, _ = visible_version(connection, principal, version_id, now=utc_now())
        [view] = _version_views(connection, [version])
        return view


def _declared_length(request: Request) -> int | None:
    value = request.headers.get("content-length")
    if value is None:
        return None
    try:
        return max(0, int(value))
    except ValueError:
        return None


def _too_large(settings: SubmissionSettings) -> ApplicationProblem:
    limit = settings.max_bytes // (1024 * 1024)
    message = f"This file is larger than {limit} MB. Upload a smaller file."
    return ApplicationProblem(
        413,
        "file_too_large",
        message,
        {"max_bytes": settings.max_bytes, "field_errors": [{"field": "file", "message": message}]},
    )


def _check(
    engine: Engine,
    principal: Principal,
    submission_id: UUID,
    key: str,
    declared: int,
    settings: SubmissionSettings,
) -> UploadTarget:
    with _transaction(engine, write=False) as connection:
        return check_upload(
            connection,
            principal,
            submission_id,
            idempotency_key=key,
            declared_size=declared,
            settings=settings,
            now=utc_now(),
        )


def _record(
    engine: Engine,
    principal: Principal,
    submission_id: UUID,
    received: ReceivedUpload,
    accepted: AcceptedFile,
    key: str,
    settings: SubmissionSettings,
    store: SubmissionFileStore,
    storage_id: str,
) -> tuple[VersionView, bool]:
    with _transaction(engine, write=True) as connection:
        version, created = record_version(
            connection,
            principal,
            submission_id,
            storage_id=storage_id,
            sha256=received.incoming.sha256,
            size=received.incoming.size,
            filename=accepted.filename,
            media_type=accepted.media_type,
            idempotency_key=key,
            settings=settings,
            now=utc_now(),
            place_file=lambda: store.quarantine(received.incoming, storage_id),
        )
        [view] = _version_views(connection, [version])
        return view, created


@router.post(
    "/submissions/{submission_id}/versions",
    response_model=VersionView,
    status_code=status.HTTP_201_CREATED,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {
                            "file": {"type": "string", "format": "binary"},
                            "sha256": {"type": "string", "pattern": "^[0-9a-fA-F]{64}$"},
                        },
                    }
                }
            },
        }
    },
)
async def upload_version_route(
    submission_id: UUID,
    request: Request,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
    settings: Settings,
    store: Store,
) -> VersionView:
    """Upload the next version; a retry with the same key and file returns the recorded one.

    The new version waits in quarantine until its malware scan is clean.
    """
    declared = _declared_length(request)
    await run_in_threadpool(
        _check,
        engine,
        principal,
        submission_id,
        idempotency_key,
        max(0, (declared or 0) - ENVELOPE_BYTES),
        settings,
    )
    if declared is not None and declared > settings.max_bytes + ENVELOPE_BYTES:
        raise _too_large(settings)
    try:
        received = await receive_upload(request, store, settings.max_bytes)
    except TooLarge as error:
        raise _too_large(settings) from error
    except UploadMalformed as error:
        raise ApplicationProblem(
            422,
            "upload_invalid",
            error.message,
            {"field_errors": [{"field": "file", "message": error.message}]},
        ) from error
    storage_id = new_storage_id()
    try:
        try:
            accepted = await run_in_threadpool(
                validate_upload,
                received.incoming.path,
                size=received.incoming.size,
                filename=received.filename,
                declared_type=received.declared_type,
                allowed=settings.allowed_kinds,
            )
        except FileRejected as error:
            raise _problem(error) from error
        if received.client_sha256 is not None and (
            received.client_sha256.lower() != received.incoming.sha256
        ):
            message = "The file changed on the way. Upload it again."
            raise ApplicationProblem(
                422,
                "checksum_mismatch",
                message,
                {"field_errors": [{"field": "file", "message": message}]},
            )
        view, created = await run_in_threadpool(
            _record,
            engine,
            principal,
            submission_id,
            received,
            accepted,
            idempotency_key,
            settings,
            store,
            storage_id,
        )
    except BaseException:
        # Nothing was recorded: remove whatever this request stored.
        received.incoming.discard()
        store.remove(storage_id, "quarantine")
        raise
    if not created:
        received.incoming.discard()
        response.status_code = status.HTTP_200_OK
    return view


def _disposition(filename: str, *, inline: bool = False) -> str:
    fallback = (
        "".join(
            character
            for character in filename
            if character.isascii() and character.isprintable() and character not in '"\\'
        ).strip()
        or "submission"
    )
    kind = "inline" if inline else "attachment"
    return f"{kind}; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename, safe='')}"


@router.get(
    "/submission-versions/{version_id}/file",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/pdf": {}, "application/octet-stream": {}}}},
)
def version_file_route(
    version_id: UUID, principal: Viewer, engine: EngineDependency, store: Store
) -> StreamingResponse:
    """The original file, re-authorized and checked against its checksum on every request."""
    return _stored_file(version_id, principal, engine, store, inline=False)


@router.get(
    "/submission-versions/{version_id}/view",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/pdf": {}}}},
)
def version_view_route(
    version_id: UUID, principal: Viewer, engine: EngineDependency, store: Store
) -> StreamingResponse:
    """A PDF version shown in the browser (RM-103), checked exactly as a download is.

    Only PDF versions open inline. A Word version from before RM-103 stays readable as
    extracted text and can still be downloaded.
    """
    return _stored_file(version_id, principal, engine, store, inline=True)


def _stored_file(
    version_id: UUID,
    principal: Principal,
    engine: Engine,
    store: SubmissionFileStore,
    *,
    inline: bool,
) -> StreamingResponse:
    with _transaction(engine, write=True) as connection:
        now = utc_now()
        version, access = visible_version(connection, principal, version_id, now=now)
        if inline and version.media_type != PDF_TYPE:
            raise ApplicationProblem(
                409,
                "view_not_available",
                "Only PDF versions open in the browser. Download this file, or read its "
                "extracted text.",
            )
        if version.scan_status == "CLEAN":
            path = store.path(version.storage_id, "clean")
            if not path.is_file() or file_sha256(path) != version.sha256:
                LOGGER.error(
                    "stored submission file failed its integrity check",
                    extra={"submission_version_id": str(version.id)},
                )
                raise ApplicationProblem(
                    500,
                    "stored_file_integrity_failed",
                    "This file failed its integrity check, so it can't be downloaded. "
                    "The problem has been logged.",
                )
        record_download(connection, principal, version, access, now=now, viewed=inline)
    digest = base64.b64encode(bytes.fromhex(version.sha256)).decode("ascii")
    chunks: Iterator[bytes] = read_chunks(store.path(version.storage_id, "clean"))
    return StreamingResponse(
        chunks,
        media_type=version.media_type,
        headers={
            "Content-Length": str(version.size_bytes),
            "Content-Disposition": _disposition(version.original_filename, inline=inline),
            "X-Content-Type-Options": "nosniff",
            # The PDF still renders in the browser's viewer under this sandbox (checked in
            # Edge for RM-103); nothing in the file runs with the application's origin.
            "Content-Security-Policy": "sandbox; default-src 'none'",
            "Cache-Control": "private, no-store",
            "Repr-Digest": f"sha-256=:{digest}:",
        },
    )


# RM-033: metadata candidates and validated submission metadata are served alongside.
router.include_router(metadata_router)
