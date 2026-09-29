"""Helpers for tests that upload, scan and submit versions (RM-031)."""

import io
import zipfile
from datetime import datetime
from typing import Any
from uuid import uuid4

from api_support import API, body, csrf
from research_support import Actor
from sqlalchemy import Engine

from app.documents_submissions.jobs import submission_job_handlers, submission_outbox_handlers
from app.documents_submissions.storage import SubmissionFileStore
from app.identity.public import utc_now
from app.integrations.public import FakeScanner, MalwareScanner
from app.system.work import relay_outbox, run_next_job

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
WORD_MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"


def pdf_bytes(text: str = "Draft report", *, encrypted: bool = False, filler: int = 0) -> bytes:
    """A small, well-formed PDF with a cross-reference table."""
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode() + b" " * filler
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 "
        b"/BaseFont /Helvetica >> >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
    ]
    if encrypted:
        objects.append(b"<< /Filter /Standard /V 2 /R 3 /Length 128 /P -44 >>")
    out = bytearray(b"%PDF-1.7\n")
    offsets: list[int] = []
    for number, item in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + item + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    trailer = b"/Size %d /Root 1 0 R" % (len(objects) + 1)
    if encrypted:
        trailer += b" /Encrypt 5 0 R"
    out += b"trailer\n<< " + trailer + b" >>\nstartxref\n%d\n%%%%EOF\n" % xref
    return bytes(out)


def docx_bytes(
    text: str = "Final report",
    *,
    main_type: str = WORD_MAIN,
    extra: dict[str, bytes] | None = None,
    names: list[str] | None = None,
) -> bytes:
    """A minimal Word package; ``extra`` adds entries and ``names`` adds empty ones."""
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="/word/document.xml" ContentType="{main_type}"/>'
        "</Types>"
    )
    relationships = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/officeDocument" Target="word/document.xml"/></Relationships>'
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", content_types)
        package.writestr("_rels/.rels", relationships)
        package.writestr("word/document.xml", document)
        for name, data in (extra or {}).items():
            package.writestr(name, data)
        for name in names or []:
            package.writestr(zipfile.ZipInfo(name), b"", compress_type=zipfile.ZIP_STORED)
    return buffer.getvalue()


def submission_ids(actor: Actor, work_id: str) -> dict[str, str]:
    response = actor.client.get(f"{API}/research-works/{work_id}/submissions")
    assert response.status_code == 200, response.text
    return {item["requirement"]["code"]: item["id"] for item in body(response)["items"]}


def upload(
    actor: Actor,
    submission_id: str,
    content: bytes | None = None,
    *,
    filename: str = "report.pdf",
    content_type: str = PDF,
    key: str | None = None,
    sha256: str | None = None,
) -> Any:
    return actor.client.post(
        f"{API}/submissions/{submission_id}/versions",
        files={"file": (filename, pdf_bytes() if content is None else content, content_type)},
        data=None if sha256 is None else {"sha256": sha256},
        headers=csrf(actor.me) | {"Idempotency-Key": key or uuid4().hex},
    )


def uploaded(actor: Actor, submission_id: str, content: bytes | None = None, **extra: Any) -> Any:
    response = upload(actor, submission_id, content, **extra)
    assert response.status_code == 201, response.text
    return body(response)


def scan(
    database: Engine,
    store: SubmissionFileStore,
    scanner: MalwareScanner | None = None,
    *,
    now: datetime | None = None,
) -> list[str]:
    """Relay upload events and run every eligible scan job; returns their outcomes."""
    relay_outbox(database, submission_outbox_handlers(), batch_size=200)
    handlers = submission_job_handlers(store, scanner or FakeScanner())
    outcomes: list[str] = []
    while True:
        outcome = run_next_job(
            database,
            handlers,
            worker_id="test-worker",
            lease_seconds=60,
            now=(lambda: now) if now is not None else utc_now,
        )
        if outcome is None:
            return outcomes
        outcomes.append(outcome)


def submit(
    actor: Actor,
    submission_id: str,
    version_id: str,
    action: str,
    revision: int,
    *,
    comment: str | None = None,
    key: str | None = None,
) -> Any:
    payload: dict[str, Any] = {
        "submission_version_id": version_id,
        "action": action,
        "workflow_revision": revision,
    }
    if comment is not None:
        payload["comment"] = comment
    return actor.client.post(
        f"{API}/submissions/{submission_id}/submit",
        json=payload,
        headers=csrf(actor.me) | {"Idempotency-Key": key or uuid4().hex},
    )


def open_submission(actor: Actor, work_id: str) -> str:
    """The one deliverable open for uploads now."""
    response = actor.client.get(f"{API}/research-works/{work_id}/submissions")
    assert response.status_code == 200, response.text
    [found] = [item["id"] for item in body(response)["items"] if item["can_upload"]]
    return found


def submitted(
    actor: Actor,
    database: Engine,
    store: SubmissionFileStore,
    work_id: str,
    action: str,
    revision: int,
    comment: str | None = None,
) -> dict[str, Any]:
    """Submit the open deliverable with a fresh clean file; returns the workflow.

    The file-bearing counterpart of ``moved`` for submission transitions.
    """
    relay_outbox(database, submission_outbox_handlers(), batch_size=200)
    submission_id = open_submission(actor, work_id)
    version = uploaded(actor, submission_id, pdf_bytes(f"{action} {uuid4().hex}"))
    scan(database, store)
    response = submit(actor, submission_id, version["id"], action, revision, comment=comment)
    assert response.status_code == 201, response.text
    workflow = actor.workflow(work_id)
    assert workflow.status_code == 200, workflow.text
    return body(workflow)
