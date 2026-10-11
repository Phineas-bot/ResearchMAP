"""Immutable submission versions, malware scanning and submission evidence (RM-031)."""

import base64
import hashlib
import os
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from api_support import API, PASSWORD, body, csrf, error_without_request_id
from conftest import BACKEND_ROOT, AppFactory
from research_support import Actor, approved_work, grant, moved, person, reviewed, science
from sqlalchemy import Engine, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from submission_support import (
    DOCX,
    PDF,
    docx_bytes,
    open_submission,
    pdf_bytes,
    scan,
    submission_ids,
    submit,
    upload,
    uploaded,
)

from app.documents_submissions.jobs import submission_outbox_handlers
from app.documents_submissions.reconcile import reconcile
from app.documents_submissions.storage import SubmissionFileStore
from app.documents_submissions.tables import submission_bindings, submission_versions
from app.governance_audit.public import audit_trail
from app.identity.cli import seed_demo
from app.identity.public import utc_now
from app.integrations.public import EICAR, FakeScanner
from app.organization.public import find_department_id
from app.system.work import background_jobs, outbox_events, relay_outbox

pytestmark = pytest.mark.postgres

REASON = "Add the missing ethics approval letter."
OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 504


def relay(database: Engine) -> None:
    relay_outbox(database, submission_outbox_handlers(), batch_size=200)


def opened_draft(app_factory: AppFactory, database: Engine) -> tuple[str, Actor, str]:
    """A BSc work at its draft submission stage; returns it, its owner and the draft."""
    work_id = approved_work(app_factory)
    relay(database)
    owner = Actor(app_factory(), "researcher")
    moved(owner, work_id, "START_DRAFT_SUBMISSION", 0)
    return work_id, owner, open_submission(owner, work_id)


def files(store: SubmissionFileStore) -> list[str]:
    """Every file under submission storage, relative to it."""
    if not store.root.exists():
        return []
    return sorted(
        path.relative_to(store.root).as_posix() for path in store.root.rglob("*") if path.is_file()
    )


def version_count(database: Engine) -> int:
    with database.connect() as connection:
        return len(connection.execute(select(submission_versions.c.id)).all())


def deliverable(actor: Actor, work_id: str, code: str = "DRAFT_REPORT") -> dict[str, Any]:
    response = actor.client.get(f"{API}/research-works/{work_id}/submissions")
    assert response.status_code == 200, response.text
    return next(item for item in body(response)["items"] if item["requirement"]["code"] == code)


def download(actor: Actor, version_id: str) -> Any:
    return actor.client.get(f"{API}/submission-versions/{version_id}/file")


def view(actor: Actor, version_id: str) -> Any:
    return actor.client.get(f"{API}/submission-versions/{version_id}/view")


def workflow_revision(actor: Actor, work_id: str) -> int:
    return body(actor.workflow(work_id))["revision"]


def binding_count(database: Engine) -> int:
    with database.connect() as connection:
        return len(connection.execute(select(submission_bindings.c.id)).all())


@pytest.fixture
def supervisor(app_factory: AppFactory, database: Engine, people: dict[str, UUID]) -> UUID:
    with database.connect() as connection:
        cs = find_department_id(connection, science(database), "CS")
    return person(
        app_factory,
        "sam",
        "Sam Supervisor",
        [{"role_code": "supervisor", "department_id": str(cs)}],
    )


def assign_supervisor(app_factory: AppFactory, work_id: str, user_id: UUID, revision: int) -> None:
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    response = coordinator.client.post(
        f"{API}/research-works/{work_id}/assignments",
        json={"role": "supervisor", "user_id": str(user_id), "team_revision": revision},
        headers=csrf(coordinator.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 201, response.text


def test_an_accepted_upload_waits_in_quarantine_until_its_scan_is_clean(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft = opened_draft(app_factory, database)
    content = pdf_bytes("Chapter one")

    version = uploaded(owner, draft, content, filename="C:\\drafts\\Chapter 1.pdf")

    assert version["version_number"] == 1
    assert version["original_filename"] == "Chapter 1.pdf"
    assert version["media_type"] == PDF
    assert version["size_bytes"] == len(content)
    assert version["sha256"] == hashlib.sha256(content).hexdigest()
    assert version["uploaded_by"]["display_name"] == "Rui Researcher"
    assert (version["scan_status"], version["scan_unavailable"]) == ("PENDING_SCAN", False)
    assert (version["submitted"], version["can_download"]) == (False, False)
    [stored] = files(submission_store)
    assert stored.startswith("quarantine/")
    assert "Chapter" not in stored
    assert deliverable(owner, work_id)["state"] == "MISSING"
    pending = download(owner, version["id"])
    assert pending.status_code == 409
    assert error_without_request_id(pending)["code"] == "version_not_available"

    assert scan(database, submission_store) == ["succeeded"]

    [promoted] = files(submission_store)
    assert promoted == stored.replace("quarantine/", "clean/")
    current = deliverable(owner, work_id)
    assert current["state"] == "READY"
    assert current["versions"][0]["scan_status"] == "CLEAN"
    assert current["versions"][0]["can_download"] is True
    with database.connect() as connection:
        actions = [
            record.action for record in audit_trail(connection, resource_id=UUID(version["id"]))
        ]
        events = connection.execute(
            select(outbox_events.c.event_type, outbox_events.c.payload).where(
                outbox_events.c.aggregate_id == UUID(version["id"])
            )
        ).all()
    assert actions == ["submission_version.uploaded", "submission_version.scanned"]
    assert [event_type for event_type, _ in events] == [
        "documents_submissions.submission_version_uploaded",
        "documents_submissions.submission_version_cleared",
    ]
    assert all("Chapter" not in str(payload) for _, payload in events)
    # A redelivered upload event queues no second scan.
    with database.begin() as connection:
        connection.execute(update(outbox_events).values(published_at=None))
    assert scan(database, submission_store) == []


def test_downloads_are_attachments_whose_bytes_match_the_checksum(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
    word_uploads: None,
) -> None:
    """A Word version from before RM-103 stays downloadable, but doesn't open inline."""
    _, owner, draft = opened_draft(app_factory, database)
    content = docx_bytes("Méthodes et résultats")
    version = uploaded(owner, draft, content, filename="Résumé draft.docx", content_type=DOCX)
    scan(database, submission_store)

    response = download(owner, version["id"])

    assert response.status_code == 200, response.text
    assert response.content == content
    assert hashlib.sha256(response.content).hexdigest() == version["sha256"]
    assert response.headers["content-type"] == DOCX
    assert response.headers["content-disposition"] == (
        "attachment; filename=\"Rsum draft.docx\"; filename*=UTF-8''R%C3%A9sum%C3%A9%20draft.docx"
    )
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-security-policy"] == "sandbox; default-src 'none'"
    assert response.headers["cache-control"] == "private, no-store"
    digest = base64.b64encode(hashlib.sha256(content).digest()).decode()
    assert response.headers["repr-digest"] == f"sha-256=:{digest}:"
    with database.connect() as connection:
        trail = audit_trail(connection, resource_id=UUID(version["id"]))
    downloaded = [record for record in trail if record.action == "submission_version.downloaded"]
    assert len(downloaded) == 1
    assert downloaded[0].details["audience"] == "owner"
    inline = view(owner, version["id"])
    assert (inline.status_code, error_without_request_id(inline)["code"]) == (
        409,
        "view_not_available",
    )


def test_a_pdf_version_opens_in_the_browser_under_the_download_safeguards(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    _, owner, draft = opened_draft(app_factory, database)
    content = pdf_bytes("Viewed inline")
    version = uploaded(owner, draft, content, filename="Résumé draft.pdf")

    pending = view(owner, version["id"])
    assert (pending.status_code, error_without_request_id(pending)["code"]) == (
        409,
        "version_not_available",
    )
    assert "can't be opened" in error_without_request_id(pending)["message"]
    scan(database, submission_store)
    response = view(owner, version["id"])

    assert response.status_code == 200, response.text
    assert response.content == content
    assert response.headers["content-type"] == PDF
    assert response.headers["content-disposition"] == (
        "inline; filename=\"Rsum draft.pdf\"; filename*=UTF-8''R%C3%A9sum%C3%A9%20draft.pdf"
    )
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-security-policy"] == "sandbox; default-src 'none'"
    assert response.headers["cache-control"] == "private, no-store"
    with database.connect() as connection:
        trail = audit_trail(connection, resource_id=UUID(version["id"]))
    viewed = [record for record in trail if record.action == "submission_version.viewed"]
    assert [record.details["audience"] for record in viewed] == ["owner"]
    assert not [record for record in trail if record.action == "submission_version.downloaded"]

    # Someone who can't see the work gets the same answer as for a missing version.
    outsider = Actor(app_factory(), "mathematician")
    assert view(outsider, version["id"]).status_code == 404
    # A file whose bytes no longer match its checksum is never shown.
    [stored] = [name for name in files(submission_store) if name.startswith("clean/")]
    (submission_store.root / stored).write_bytes(content + b"tampered")
    tampered = view(owner, version["id"])
    assert (tampered.status_code, error_without_request_id(tampered)["code"]) == (
        500,
        "stored_file_integrity_failed",
    )


def test_word_uploads_are_refused_with_a_clear_message(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft = opened_draft(app_factory, database)

    response = upload(owner, draft, docx_bytes("Thesis"), filename="thesis.docx", content_type=DOCX)

    assert response.status_code == 415, response.text
    problem = error_without_request_id(response)
    assert problem["code"] == "pdf_required"
    assert "Save your document as a PDF" in problem["message"]
    assert problem["details"]["field_errors"][0]["field"] == "file"
    assert version_count(database) == 0
    assert files(submission_store) == []
    policy = body(owner.client.get(f"{API}/research-works/{work_id}/submissions"))["upload_policy"]
    assert policy["allowed_types"] == ["pdf"]


def multipart(name: str, content: bytes, content_type: str) -> tuple[bytes, str]:
    boundary = uuid4().hex
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode()
    return head + content + f"\r\n--{boundary}--\r\n".encode(), boundary


def test_rejected_uploads_leave_no_record_and_no_file(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
    word_uploads: None,
) -> None:
    """The Word structure checks still hold wherever Word is accepted (before RM-103)."""
    _, owner, draft = opened_draft(app_factory, database)
    good = pdf_bytes()
    cases: list[tuple[str, dict[str, Any], int, str]] = [
        ("text file", {"content": b"notes", "filename": "notes.txt"}, 415, "unsupported_file_type"),
        (
            "PDF named .docx",
            {"content": good, "filename": "report.docx", "content_type": DOCX},
            415,
            "file_type_mismatch",
        ),
        (
            "declared as Word",
            {"content": good, "content_type": "application/msword"},
            415,
            "file_type_mismatch",
        ),
        ("not a PDF at all", {"content": b"GIF89a" + b"\0" * 64}, 415, "unsupported_file_type"),
        ("empty", {"content": b""}, 422, "file_empty"),
        ("truncated PDF", {"content": good[: len(good) // 2]}, 422, "file_malformed"),
        ("encrypted PDF", {"content": pdf_bytes(encrypted=True)}, 422, "file_encrypted"),
        ("checksum mismatch", {"content": good, "sha256": "0" * 64}, 422, "checksum_mismatch"),
        (
            "password-protected Word",
            {"content": OLE, "filename": "r.docx", "content_type": DOCX},
            422,
            "file_encrypted",
        ),
        (
            "macros",
            {
                "content": docx_bytes(extra={"word/vbaProject.bin": b"\1\2"}),
                "filename": "r.docx",
                "content_type": DOCX,
            },
            422,
            "file_contains_macros",
        ),
        (
            "macro-enabled type",
            {
                "content": docx_bytes(
                    main_type="application/vnd.ms-word.document.macroEnabled.main+xml"
                ),
                "filename": "r.docx",
                "content_type": DOCX,
            },
            422,
            "file_contains_macros",
        ),
        (
            "Word template",
            {
                "content": docx_bytes(
                    main_type=(
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml"
                    )
                ),
                "filename": "r.docx",
                "content_type": DOCX,
            },
            422,
            "file_malformed",
        ),
        (
            "unsafe path",
            {
                "content": docx_bytes(extra={"../../evil.xml": b"<x/>"}),
                "filename": "r.docx",
                "content_type": DOCX,
            },
            422,
            "file_unsafe_package",
        ),
        (
            "absolute path",
            {
                "content": docx_bytes(extra={"/etc/evil.xml": b"<x/>"}),
                "filename": "r.docx",
                "content_type": DOCX,
            },
            422,
            "file_unsafe_package",
        ),
        (
            "duplicate entry",
            {
                "content": docx_bytes(extra={"WORD/document.xml": b"<x/>"}),
                "filename": "r.docx",
                "content_type": DOCX,
            },
            422,
            "file_unsafe_package",
        ),
        (
            "too many entries",
            {
                "content": docx_bytes(names=[f"x/{n}" for n in range(2000)]),
                "filename": "r.docx",
                "content_type": DOCX,
            },
            422,
            "file_unsafe_package",
        ),
        (
            "compression bomb",
            {
                "content": docx_bytes(extra={"word/media/pad.bin": b"\0" * 4_000_000}),
                "filename": "r.docx",
                "content_type": DOCX,
            },
            422,
            "file_unsafe_package",
        ),
        (
            "broken ZIP",
            {"content": b"PK\x03\x04" + b"\0" * 200, "filename": "r.docx", "content_type": DOCX},
            422,
            "file_malformed",
        ),
        ("declared too large", {"content": pdf_bytes(filler=400_000)}, 413, "file_too_large"),
    ]

    for label, arguments, status, code in cases:
        response = upload(owner, draft, **arguments)
        assert response.status_code == status, (label, response.text)
        problem = error_without_request_id(response)
        assert problem["code"] == code, label
        assert problem["details"]["field_errors"][0]["field"] == "file", label
        assert version_count(database) == 0, label
        assert files(submission_store) == [], (label, files(submission_store))

    not_multipart = owner.client.post(
        f"{API}/submissions/{draft}/versions",
        content=good,
        headers=csrf(owner.me) | {"Idempotency-Key": uuid4().hex, "Content-Type": PDF},
    )
    assert not_multipart.status_code == 422
    assert error_without_request_id(not_multipart)["code"] == "upload_invalid"
    assert files(submission_store) == []


def test_the_size_limit_holds_while_streaming(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    _, owner, draft = opened_draft(app_factory, database)
    payload, boundary = multipart("big.pdf", pdf_bytes(filler=300_000), PDF)
    sent: list[int] = []

    def chunked() -> Iterator[bytes]:
        # No Content-Length: the server can only find out by reading.
        for start in range(0, len(payload), 16 * 1024):
            sent.append(start)
            yield payload[start : start + 16 * 1024]

    response = owner.client.post(
        f"{API}/submissions/{draft}/versions",
        content=chunked(),
        headers=csrf(owner.me)
        | {
            "Idempotency-Key": uuid4().hex,
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
    )

    assert response.status_code == 413, response.text
    assert error_without_request_id(response)["details"]["max_bytes"] == 256 * 1024
    assert version_count(database) == 0
    assert files(submission_store) == []


def test_only_participants_acting_as_researchers_upload_and_hidden_work_stays_hidden(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id = approved_work(app_factory)
    relay(database)
    owner = Actor(app_factory(), "researcher")
    draft = submission_ids(owner, work_id)["DRAFT_REPORT"]
    upcoming = upload(owner, draft)
    assert upcoming.status_code == 409
    assert error_without_request_id(upcoming)["code"] == "submission_not_open"
    moved(owner, work_id, "START_DRAFT_SUBMISSION", 0)
    version = uploaded(owner, draft)
    scan(database, submission_store)

    coordinator = Actor(app_factory(), "coordinator")
    refused = upload(coordinator, draft, pdf_bytes("coordinator"))
    assert refused.status_code == 403
    assert error_without_request_id(refused)["code"] == "upload_not_permitted"
    assert deliverable(coordinator, work_id)["can_upload"] is False

    # A co-researcher acting as a researcher uploads too.
    cleo = person(
        app_factory,
        "cleo",
        "Cleo Colleague",
        [{"role_code": "researcher", "department_id": deliverable_department(database)}],
    )
    added = coordinator.client.post(
        f"{API}/research-works/{work_id}/participants",
        json={"user_id": str(cleo), "team_revision": 0},
        headers=csrf(coordinator.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert added.status_code == 201, added.text
    colleague = Actor(app_factory(), "cleo")
    assert uploaded(colleague, draft, pdf_bytes("from Cleo"))["version_number"] == 2

    for outsider in (Actor(app_factory(), "mathematician"), Actor(app_factory(), "admin")):
        for response in (
            outsider.client.get(f"{API}/research-works/{work_id}/submissions"),
            outsider.client.get(f"{API}/submissions/{draft}"),
            outsider.client.get(f"{API}/submission-versions/{version['id']}"),
            download(outsider, version["id"]),
            upload(outsider, draft, pdf_bytes("outsider")),
            submit(outsider, draft, version["id"], "SUBMIT_DRAFT", 1),
        ):
            assert response.status_code == 404, (outsider.name, response.text)
            assert error_without_request_id(response)["code"] == "not_found"
    assert version_count(database) == 2


def deliverable_department(database: Engine) -> str:
    with database.connect() as connection:
        return str(find_department_id(connection, science(database), "CS"))


def test_staff_see_requirement_status_but_only_submitted_versions(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    supervisor: UUID,
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft = opened_draft(app_factory, database)
    assign_supervisor(app_factory, work_id, supervisor, 0)
    first = uploaded(owner, draft, pdf_bytes("first draft"))
    scan(database, submission_store)
    coordinator = Actor(app_factory(), "coordinator")
    sam = Actor(app_factory(), "sam")

    seen = deliverable(coordinator, work_id)
    assert (seen["state"], seen["versions"]) == ("READY", [])
    assert body(coordinator.client.get(f"{API}/submissions/{draft}"))["versions"] == []
    for response in (
        coordinator.client.get(f"{API}/submission-versions/{first['id']}"),
        download(coordinator, first["id"]),
    ):
        assert response.status_code == 404, response.text

    submitted = submit(owner, draft, first["id"], "SUBMIT_DRAFT", 1)
    assert submitted.status_code == 201, submitted.text
    reviewed(sam, database, work_id, "REQUEST_SUPERVISOR_CORRECTIONS", 2, REASON)
    second = uploaded(owner, draft, pdf_bytes("second draft"))
    scan(database, submission_store)

    for staff in (coordinator, sam):
        versions = deliverable(staff, work_id)["versions"]
        assert [item["id"] for item in versions] == [first["id"]], staff.name
        assert versions[0]["submitted"] is True
        assert download(staff, first["id"]).status_code == 200
        assert download(staff, second["id"]).status_code == 404
    assert [item["id"] for item in deliverable(owner, work_id)["versions"]] == [
        second["id"],
        first["id"],
    ]


def test_an_idempotent_retry_returns_the_version_and_a_reused_key_conflicts(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft = opened_draft(app_factory, database)
    final = submission_ids(owner, work_id)["FINAL_REPORT"]
    content = pdf_bytes("retry me")
    key = uuid4().hex

    first = upload(owner, draft, content, key=key)
    retry = upload(owner, draft, content, key=key)
    changed = upload(owner, draft, pdf_bytes("something else"), key=key)
    elsewhere = upload(owner, final, content, key=key)

    assert first.status_code == 201, first.text
    assert retry.status_code == 200, retry.text
    assert body(retry) == body(first)
    for response in (changed, elsewhere):
        assert response.status_code == 409, response.text
        assert error_without_request_id(response)["code"] == "idempotency_key_reused"
    assert version_count(database) == 1
    assert len(files(submission_store)) == 1


def test_identical_content_is_never_accepted_twice_for_a_requirement(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    _, owner, draft = opened_draft(app_factory, database)
    first = pdf_bytes("one")
    uploaded(owner, draft, first)
    uploaded(owner, draft, pdf_bytes("two"))

    again = upload(owner, draft, first)

    assert again.status_code == 409
    assert error_without_request_id(again) == {
        "code": "duplicate_version",
        "message": "This file is identical to version 1. Upload a changed file.",
        "details": {"version_number": 1},
    }
    assert version_count(database) == 2
    assert len(files(submission_store)) == 2


def test_concurrent_uploads_get_distinct_version_numbers(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    _, _, draft = opened_draft(app_factory, database)
    uploaders = [Actor(app_factory(), "researcher") for _ in range(4)]

    def send(pair: tuple[int, Actor]) -> int:
        number, actor = pair
        return upload(actor, draft, pdf_bytes(f"parallel {number}")).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(send, enumerate(uploaders)))

    assert statuses == [201] * 4
    with database.connect() as connection:
        numbers = sorted(connection.execute(select(submission_versions.c.version_number)).scalars())
    assert numbers == [1, 2, 3, 4]
    assert len(files(submission_store)) == 4
    with pytest.raises(IntegrityError), database.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO submission_versions (id, submission_id, version_number, storage_id,"
                " original_filename, media_type, size_bytes, sha256, uploaded_by, uploaded_at,"
                " idempotency_key) SELECT gen_random_uuid(), submission_id, version_number,"
                " md5(random()::text), original_filename, media_type, size_bytes,"
                " md5(random()::text)"
                " || md5(random()::text), uploaded_by, uploaded_at, 'another-key'"
                " FROM submission_versions LIMIT 1"
            )
        )


def test_uploads_are_rate_limited_per_person(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    _, owner, draft = opened_draft(app_factory, database)
    for number in range(8):
        uploaded(owner, draft, pdf_bytes(f"rate {number}"))

    limited = upload(owner, draft, pdf_bytes("one too many"))

    assert limited.status_code == 429
    problem = error_without_request_id(limited)
    assert problem["code"] == "upload_rate_limited"
    assert 0 < problem["details"]["retry_after_seconds"] <= 3600
    assert version_count(database) == 8
    assert len(files(submission_store)) == 8


def test_each_work_has_a_storage_quota(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    _, owner, draft = opened_draft(app_factory, database)
    for number in range(4):
        uploaded(owner, draft, pdf_bytes(f"quota {number}", filler=250_000))

    over = upload(owner, draft, pdf_bytes("over quota", filler=250_000))

    assert over.status_code == 409
    assert error_without_request_id(over)["code"] == "storage_quota_exceeded"
    assert version_count(database) == 4
    assert len(files(submission_store)) == 4


def test_an_infected_file_stays_quarantined_and_unavailable(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft = opened_draft(app_factory, database)
    infected = uploaded(owner, draft, pdf_bytes(EICAR.decode()))

    assert scan(database, submission_store) == ["succeeded"]

    [stored] = files(submission_store)
    assert stored.startswith("quarantine/")
    seen = deliverable(owner, work_id)
    assert seen["state"] == "MISSING"
    assert seen["versions"][0]["scan_status"] == "INFECTED"
    assert seen["versions"][0]["can_download"] is False
    for response, code in (
        (download(owner, infected["id"]), "version_not_available"),
        (submit(owner, draft, infected["id"], "SUBMIT_DRAFT", 1), "version_not_clean"),
    ):
        assert response.status_code == 409, response.text
        assert error_without_request_id(response)["code"] == code
    assert workflow_revision(owner, work_id) == 1
    with database.connect() as connection:
        event_types = connection.execute(
            select(outbox_events.c.event_type).where(
                outbox_events.c.aggregate_id == UUID(infected["id"])
            )
        ).scalars()
        scanned = [
            record
            for record in audit_trail(connection, resource_id=UUID(infected["id"]))
            if record.action == "submission_version.scanned"
        ]
    assert "documents_submissions.submission_version_quarantined" in list(event_types)
    assert scanned[0].details["finding"] == "Eicar-Test-Signature"


def test_a_scanner_failure_leaves_the_version_pending_and_retryable(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft = opened_draft(app_factory, database)
    version = uploaded(owner, draft)

    assert scan(database, submission_store, FakeScanner(available=False)) == ["queued"]

    failing = deliverable(owner, work_id)["versions"][0]
    assert (failing["scan_status"], failing["scan_unavailable"]) == ("PENDING_SCAN", True)
    assert download(owner, version["id"]).status_code == 409
    with database.connect() as connection:
        job = connection.execute(select(background_jobs)).mappings().one()
    assert (job["status"], job["last_error"]) == ("queued", "ScannerUnavailable")
    assert files(submission_store)[0].startswith("quarantine/")

    later = utc_now() + timedelta(hours=1)
    assert scan(database, submission_store, now=later) == ["succeeded"]
    recovered = deliverable(owner, work_id)["versions"][0]
    assert (recovered["scan_status"], recovered["scan_unavailable"]) == ("CLEAN", False)


def test_a_tampered_file_is_never_marked_clean_or_served(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft = opened_draft(app_factory, database)
    tampered = uploaded(owner, draft, pdf_bytes("original"))
    (submission_store.root / files(submission_store)[0]).write_bytes(pdf_bytes("swapped"))

    assert scan(database, submission_store) == ["failed"]

    assert deliverable(owner, work_id)["versions"][0]["scan_status"] == "PENDING_SCAN"
    assert download(owner, tampered["id"]).status_code == 409

    served = uploaded(owner, draft, pdf_bytes("served"))
    scan(database, submission_store)
    clean_path = submission_store.path(
        next(Path(name).name for name in files(submission_store) if name.startswith("clean/")),
        "clean",
    )
    clean_path.write_bytes(pdf_bytes("changed on disk"))
    before = len(audit_records(database, served["id"]))

    refused = download(owner, served["id"])

    assert refused.status_code == 500
    assert error_without_request_id(refused)["code"] == "stored_file_integrity_failed"
    assert len(audit_records(database, served["id"])) == before


def audit_records(database: Engine, resource_id: str) -> list[str]:
    with database.connect() as connection:
        return [record.action for record in audit_trail(connection, resource_id=UUID(resource_id))]


def test_submission_transitions_need_a_clean_version_through_the_orchestrator(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft = opened_draft(app_factory, database)
    final = submission_ids(owner, work_id)["FINAL_REPORT"]
    other_work, _, other_draft = opened_draft(app_factory, database)
    foreign = uploaded(owner, other_draft, pdf_bytes("another work"))
    pending = uploaded(owner, draft, pdf_bytes("not scanned yet"))

    [action] = body(owner.workflow(work_id))["actions"]
    assert (action["code"], action["requires_submission"]) == ("SUBMIT_DRAFT", True)
    generic = owner.move(work_id, "SUBMIT_DRAFT", 1)
    assert generic.status_code == 409
    assert error_without_request_id(generic) == {
        "code": "submission_file_required",
        "message": (
            "Submit this step from its deliverable, with a file that passed its malware scan."
        ),
        "details": {"current_revision": 1, "current_stage": "DRAFT_SUBMISSION"},
    }
    cases = [
        (submit(owner, draft, pending["id"], "SUBMIT_DRAFT", 1), 409, "version_not_clean"),
        (submit(owner, draft, pending["id"], "SUBMIT_DRAFT", 0), 409, "workflow_revision_changed"),
        (submit(owner, draft, foreign["id"], "SUBMIT_DRAFT", 1), 422, "submission_invalid"),
        (submit(owner, final, pending["id"], "SUBMIT_DRAFT", 1), 409, "submission_not_open"),
        (
            submit(owner, draft, pending["id"], "START_DRAFT_SUBMISSION", 1),
            422,
            "transition_invalid",
        ),
        (
            submit(Actor(app_factory(), "coordinator"), draft, pending["id"], "SUBMIT_DRAFT", 1),
            403,
            "workflow_action_not_permitted",
        ),
    ]

    for response, status, code in cases:
        assert response.status_code == status, (code, response.text)
        assert error_without_request_id(response)["code"] == code
    # Every refusal rolled the workflow step back with the binding.
    assert workflow_revision(owner, work_id) == 1
    assert workflow_revision(owner, other_work) == 1
    assert binding_count(database) == 0


def test_submitting_binds_the_exact_version_in_one_transaction(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft = opened_draft(app_factory, database)
    _, _, other_draft = opened_draft(app_factory, database)
    chosen = uploaded(owner, draft, pdf_bytes("chosen"))
    later = uploaded(owner, draft, pdf_bytes("later, still scanning"))
    foreign = uploaded(owner, other_draft, pdf_bytes("foreign"))
    scan(database, submission_store)
    key = uuid4().hex

    created = submit(owner, draft, chosen["id"], "SUBMIT_DRAFT", 1, comment="First draft.", key=key)
    retry = submit(owner, draft, chosen["id"], "SUBMIT_DRAFT", 1, comment="First draft.", key=key)
    reused = submit(owner, draft, foreign["id"], "SUBMIT_DRAFT", 1, comment="First draft.", key=key)

    assert created.status_code == 201, created.text
    result = body(created)
    assert result["submission_version_id"] == chosen["id"]
    assert (result["action"], result["workflow_revision"]) == ("SUBMIT_DRAFT", 2)
    assert retry.status_code == 200, retry.text
    assert body(retry) == result
    assert reused.status_code == 409
    assert error_without_request_id(reused)["code"] == "idempotency_key_reused"
    workflow = body(owner.workflow(work_id))
    assert (workflow["current_stage"]["code"], workflow["revision"]) == ("SUPERVISOR_REVIEW", 2)
    current = deliverable(owner, work_id)
    assert (current["state"], current["submitted_version_id"]) == ("SUBMITTED", chosen["id"])
    assert current["submitted_at"] == result["submitted_at"]
    assert [item["submitted"] for item in current["versions"]] == [False, True]
    assert later["id"] == current["versions"][0]["id"]
    assert binding_count(database) == 1
    closed = upload(owner, draft, pdf_bytes("too late"))
    assert closed.status_code == 409
    assert error_without_request_id(closed)["code"] == "submission_not_open"
    with database.connect() as connection:
        transition = next(
            record
            for record in audit_trail(connection, resource_id=UUID(work_id))
            if record.action == "research_work.transitioned"
            and record.details["action"] == "SUBMIT_DRAFT"
        )
        submitted_events = connection.execute(
            select(outbox_events.c.payload).where(
                outbox_events.c.event_type == "documents_submissions.submission_version_submitted"
            )
        ).scalars()
    assert transition.details["submission_version_id"] == chosen["id"]
    assert [event["workflow_revision"] for event in submitted_events] == [2]
    assert "submission_version.submitted" in audit_records(database, chosen["id"])


def test_a_correction_adds_a_later_version_and_keeps_the_earlier_one(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    supervisor: UUID,
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft = opened_draft(app_factory, database)
    assign_supervisor(app_factory, work_id, supervisor, 0)
    original = pdf_bytes("first draft")
    first = uploaded(owner, draft, original)
    scan(database, submission_store)
    assert submit(owner, draft, first["id"], "SUBMIT_DRAFT", 1).status_code == 201
    reviewed(
        Actor(app_factory(), "sam"),
        database,
        work_id,
        "REQUEST_SUPERVISOR_CORRECTIONS",
        2,
        REASON,
    )
    assert deliverable(owner, work_id)["state"] == "CORRECTIONS_REQUESTED"

    assert deliverable(owner, work_id)["submittable_version_id"] is None
    stale = submit(owner, draft, first["id"], "SUBMIT_CORRECTIONS", 3)
    same = upload(owner, draft, original)
    corrected = uploaded(owner, draft, pdf_bytes("corrected draft"))
    scan(database, submission_store)
    ready = deliverable(owner, work_id)
    resubmitted = submit(owner, draft, corrected["id"], "SUBMIT_CORRECTIONS", 3)

    assert stale.status_code == 409
    assert error_without_request_id(stale)["code"] == "version_from_earlier_round"
    assert error_without_request_id(same)["code"] == "duplicate_version"
    assert corrected["version_number"] == 2
    assert (ready["state"], ready["corrections_from"]) == ("READY", "Supervisor review")
    # The earlier round's clean version is never offered for this round.
    assert ready["submittable_version_id"] == corrected["id"]
    assert resubmitted.status_code == 201, resubmitted.text
    current = deliverable(owner, work_id)
    assert (current["state"], current["submitted_version_id"]) == ("SUBMITTED", corrected["id"])
    # The earlier version is unchanged: the same record, and the same bytes.
    assert download(owner, first["id"]).content == original
    assert body(owner.client.get(f"{API}/submission-versions/{first['id']}")) == first | {
        "scan_status": "CLEAN",
        "can_download": True,
        "submitted": True,
    }


def test_versions_scans_bindings_and_evidence_are_protected_by_the_database(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    _, owner, draft = opened_draft(app_factory, database)
    version = uploaded(owner, draft)
    scan(database, submission_store)
    assert submit(owner, draft, version["id"], "SUBMIT_DRAFT", 1).status_code == 201

    for statement in (
        "UPDATE submission_versions SET original_filename = 'renamed.pdf'",
        "UPDATE submission_versions SET sha256 = repeat('0', 64)",
        "DELETE FROM submission_versions",
        "UPDATE submission_version_scans SET status = 'INFECTED'",
        "UPDATE submission_version_scans SET status = 'PENDING_SCAN', scanned_at = NULL",
        "DELETE FROM submission_version_scans",
        "UPDATE submission_bindings SET action = 'SUBMIT_FINAL_VERSION'",
        "DELETE FROM submission_bindings",
        "DELETE FROM workflow_transition_evidence",
    ):
        with pytest.raises(DBAPIError), database.begin() as connection:
            connection.execute(text(statement))


def age(path: Path, hours: float) -> None:
    moment = time.time() - hours * 3600
    os.utime(path, (moment, moment))


def test_reconciliation_removes_only_stale_unreferenced_files(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    _, owner, draft = opened_draft(app_factory, database)
    clean = uploaded(owner, draft, pdf_bytes("kept clean"))
    uploaded(owner, draft, pdf_bytes(EICAR.decode()))
    scan(database, submission_store)
    kept = [submission_store.root / name for name in files(submission_store)]
    with database.connect() as connection:
        clean_id = connection.execute(
            select(submission_versions.c.storage_id).where(
                submission_versions.c.id == UUID(clean["id"])
            )
        ).scalar_one()
    leftover = submission_store.path(clean_id, "quarantine")
    leftover.parent.mkdir(parents=True, exist_ok=True)
    leftover.write_bytes(submission_store.path(clean_id, "clean").read_bytes())
    orphan = submission_store.path(uuid4().hex, "quarantine")
    orphan.parent.mkdir(parents=True, exist_ok=True)
    orphan.write_bytes(b"orphan")
    young = submission_store.path(uuid4().hex, "clean")
    young.parent.mkdir(parents=True, exist_ok=True)
    young.write_bytes(b"still arriving")
    abandoned = submission_store.receive(1024)
    abandoned.write(b"partial")
    abandoned.finish()
    for path in [*kept, leftover, orphan, abandoned.path]:
        age(path, 48)

    dry = reconcile(database, submission_store, retention_hours=24, apply=False)
    assert (dry.stale_incoming, dry.unreferenced, dry.promoted_leftovers) == (1, 1, 1)
    assert all(path.exists() for path in [*kept, leftover, orphan, young, abandoned.path])

    applied = reconcile(database, submission_store, retention_hours=24, apply=True)

    assert applied.removed_paths == dry.removed_paths
    assert not any(path.exists() for path in (leftover, orphan, abandoned.path))
    assert all(path.exists() for path in [*kept, young])
    assert download(owner, clean["id"]).status_code == 200


def test_reconciliation_requeues_scans_that_gave_up(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work_id, owner, draft = opened_draft(app_factory, database)
    uploaded(owner, draft)
    scan(database, submission_store, FakeScanner(available=False))
    with database.begin() as connection:
        connection.execute(update(background_jobs).values(status="failed"))
    assert deliverable(owner, work_id)["versions"][0]["scan_unavailable"] is True

    report = reconcile(database, submission_store, retention_hours=24, apply=True)

    assert report.rescans == 1
    assert deliverable(owner, work_id)["versions"][0]["scan_unavailable"] is False
    assert scan(database, submission_store) == ["succeeded"]
    assert deliverable(owner, work_id)["versions"][0]["scan_status"] == "CLEAN"
    assert reconcile(database, submission_store, retention_hours=24, apply=True).rescans == 0


def test_the_downgrade_refuses_to_discard_versions(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", os.environ["TEST_DATABASE_URL"].replace("%", "%%"))
    command.downgrade(config, "20261002_0011")
    command.upgrade(config, "head")
    # The round trip drops the semesters (RM-105); the demo seed adds them back.
    with database.begin() as connection:
        seed_demo(connection, password=PASSWORD, now=utc_now())
    work_id, owner, draft = opened_draft(app_factory, database)
    # The round trip seeded the submission transitions' evidence rule again.
    assert body(owner.workflow(work_id))["actions"][0]["requires_submission"] is True
    uploaded(owner, draft)

    with pytest.raises(RuntimeError, match="submission versions would be lost"):
        command.downgrade(config, "20261002_0011")
    assert version_count(database) == 1


def test_faculty_research_submits_its_output_with_a_file(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    grant(
        app_factory, people["mathematician"], "faculty_administrator", faculty_id=science(database)
    )
    work_id = approved_work(app_factory, "FACULTY_RESEARCH")
    relay(database)
    owner = Actor(app_factory(), "researcher")
    moved(owner, work_id, "START_OUTPUT_SUBMISSION", 0)
    output = open_submission(owner, work_id)
    version = uploaded(owner, output, pdf_bytes("Faculty output"), filename="o.pdf")
    scan(database, submission_store)

    response = submit(owner, output, version["id"], "SUBMIT_OUTPUT", 1)

    assert response.status_code == 201, response.text
    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")
    assert download(dean, version["id"]).status_code == 200
