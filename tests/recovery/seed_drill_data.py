"""Seed a disposable recovery-drill stack through its real API (RM-091).

Runs inside the source project's ``api`` container, after ``seed-demo``:

    docker compose -p researchmap-recovery exec -T api python - < tests/recovery/seed_drill_data.py

It creates, through the same requests the workspace makes:

- a proposal, submitted and approved, which creates a ResearchWork and runs a
  related-work check (proposal embeddings);
- a PDF uploaded to that work, scanned by ClamAV, processed and submitted (a stored
  file, chunks, a search document and the graph);
- a historical import batch, staged, scanned, validated, approved and committed (an
  imported work with its own stored file).

It prints one JSON line naming what it created. Every wait is bounded.
"""

import hashlib
import http.cookiejar
import json
import time
import urllib.error
import urllib.request
import uuid
from typing import Any

from sqlalchemy import text

from app.system.database import create_database_engine
from app.system.settings import RuntimeSettings

BASE = "http://127.0.0.1:8000/api/v1"
PASSWORD = "researchmap-demo-only"


class Failure(Exception):
    pass


class Actor:
    def __init__(self, local: str) -> None:
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        status, me = self.call(
            "POST", "/auth/sign-in", {"email": f"{local}@researchmap.test", "password": PASSWORD}
        )
        expect(status, 200, me)
        self.me: dict[str, Any] = me

    def call(
        self,
        method: str,
        path: str,
        payload: Any = None,
        *,
        key: str | None = None,
        form: tuple[str, str, bytes] | None = None,
    ) -> tuple[int, Any]:
        headers = {}
        data = None
        if hasattr(self, "me"):
            headers["X-CSRF-Token"] = self.me["csrf_token"]
        if key:
            headers["Idempotency-Key"] = key
        if form is not None:
            filename, media_type, content = form
            boundary = uuid.uuid4().hex
            data = (
                (
                    f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                    f'filename="{filename}"\r\nContent-Type: {media_type}\r\n\r\n'
                ).encode()
                + content
                + f"\r\n--{boundary}--\r\n".encode()
            )
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        elif payload is not None:
            data = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(request, timeout=60) as response:
                raw = response.read()
                status = response.status
        except urllib.error.HTTPError as error:
            raw = error.read()
            status = error.code
        try:
            return status, json.loads(raw) if raw else None
        except json.JSONDecodeError:
            return status, raw.decode("utf-8", "replace")

    def act_as(self, role_code: str) -> None:
        assignment = next(
            (role for role in self.me["roles"] if role["role_code"] == role_code), None
        )
        if assignment is None:
            raise Failure(f"no {role_code} assignment")
        status, me = self.call(
            "PUT", "/me/active-role", {"assignment_id": assignment["assignment_id"]}
        )
        expect(status, 200, me)
        self.me = me


def expect(status: int, wanted: int | set[int], body: Any) -> None:
    allowed = {wanted} if isinstance(wanted, int) else wanted
    if status not in allowed:
        raise Failure(f"HTTP {status}: {str(body)[:600]}")


def wait(description: str, probe: Any, *, attempts: int = 150, delay: float = 2.0) -> Any:
    for _ in range(attempts):
        value = probe()
        if value:
            return value
        time.sleep(delay)
    raise Failure(f"timed out waiting for {description}")


def pdf(lines: str) -> bytes:
    content = f"BT /F1 12 Tf 72 720 Td ({lines}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for number, item in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + item + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 5\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref
    return bytes(out)


def default_semester(actor: Actor) -> str:
    status, semesters = actor.call("GET", "/semesters?selectable=true")
    expect(status, 200, semesters)
    return next(item["id"] for item in semesters["items"] if item.get("default"))


def submitted_work() -> dict[str, str]:
    researcher = Actor("researcher")
    status, proposal = researcher.call(
        "POST",
        "/proposals",
        {
            "research_type": "BSC_PROJECT",
            # RM-105: a proposal needs a current or upcoming semester; seed-demo creates
            # them, and this takes the one the form pre-selects.
            "semester_id": default_semester(researcher),
            "title": "Campus energy demand",
            "keywords": ["energy"],
        },
    )
    expect(status, 201, proposal)
    status, revised = researcher.call(
        "POST",
        f"/proposals/{proposal['id']}/versions",
        {
            "base_version_number": 1,
            "title": "Forecasting campus energy demand from smart meters",
            "abstract": "Half-hourly meter readings forecast building demand on campus.",
            "keywords": ["energy demand", "smart meters"],
            "methodology_summary": "Gradient-boosted forecasts validated on two years of data.",
        },
    )
    expect(status, 201, revised)
    revision_id = revised["current_revision"]["id"]
    status, submitted = researcher.call(
        "POST", f"/proposals/{proposal['id']}/submit", {"base_version_number": 2}
    )
    expect(status, {200, 201}, submitted)

    coordinator = Actor("coordinator")

    def check_finished() -> Any:
        status, check = coordinator.call("GET", f"/proposal-versions/{revision_id}/analysis")
        return check if status == 200 and check.get("state") in {"completed", "failed"} else None

    check = wait("the related-work check", check_finished)
    if check["state"] != "completed":
        raise Failure(f"related-work check {check['state']}")
    status, decided = coordinator.call(
        "POST",
        f"/proposal-versions/{revision_id}/reviews",
        {"decision": "approve", "rationale": "Well scoped for the recovery drill."},
    )
    expect(status, 201, decided)
    status, approved = researcher.call("GET", f"/proposals/{proposal['id']}")
    expect(status, 200, approved)
    work_id = approved["research_work"]["id"]
    department_id = approved["department"]["id"]

    status, step = researcher.call(
        "POST",
        f"/research-works/{work_id}/transitions",
        {"action": "START_DRAFT_SUBMISSION", "workflow_revision": 0},
        key="drill-start-draft",
    )
    expect(status, 201, step)

    def prepared() -> Any:
        status, listing = researcher.call("GET", f"/research-works/{work_id}/submissions")
        return listing if status == 200 and listing.get("prepared") else None

    submission_id = wait("submission requirements", prepared)["items"][0]["id"]
    content = pdf("Forecasting campus energy demand from half-hourly smart meter readings")
    status, version = researcher.call(
        "POST",
        f"/submissions/{submission_id}/versions",
        key="drill-upload-draft",
        form=("Energy draft.pdf", "application/pdf", content),
    )
    expect(status, 201, version)

    def scanned() -> Any:
        status, current = researcher.call("GET", f"/submission-versions/{version['id']}")
        return current if status == 200 and current["scan_status"] != "PENDING_SCAN" else None

    if wait("the malware scan", scanned)["scan_status"] != "CLEAN":
        raise Failure("the drill PDF was not scanned clean")
    status, bound = researcher.call(
        "POST",
        f"/submissions/{submission_id}/submit",
        {
            "submission_version_id": version["id"],
            "action": "SUBMIT_DRAFT",
            "workflow_revision": 1,
        },
        key="drill-submit-draft",
    )
    expect(status, 201, bound)
    return {
        "research_work_id": work_id,
        "department_id": department_id,
        "submission_version_id": version["id"],
        "sha256": hashlib.sha256(content).hexdigest(),
    }


def imported_work(department_id: str) -> dict[str, str]:
    settings = RuntimeSettings.from_environment()
    engine = create_database_engine(settings.database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO research_areas (id, code, name, active, created_at) "
                    "VALUES (:id, 'BUILDING-ENERGY', 'Building energy', true, now()) "
                    "ON CONFLICT DO NOTHING"
                ),
                {"id": uuid.uuid4()},
            )
    finally:
        engine.dispose()

    admin = Actor("admin")
    status, granted = admin.call(
        "POST",
        f"/admin/users/{admin.me['user']['id']}/role-assignments",
        {"role_code": "research_administrator"},
    )
    expect(status, {200, 201}, granted)
    archivist = Actor("admin")
    archivist.act_as("research_administrator")

    content = pdf("Occupancy sensors scheduled heating in teaching buildings during 2019")
    record = {
        "source_id": "DRILL-2019-1",
        "research_type": "BSC_PROJECT",
        "title": "Occupancy-scheduled heating in teaching buildings",
        "abstract": "Occupancy sensors scheduled heating in teaching buildings.",
        "keywords": ["energy demand", "heating"],
        "academic_year": "2019/2020",
        "status": "archived",
        "lead": {"name": "Rui Researcher", "email": "researcher@researchmap.test"},
        "co_researchers": [],
        "supervisor": {"name": "Cora Coordinator", "email": "coordinator@researchmap.test"},
        "research_areas": ["Building energy"],
        "document": {"filename": "heating.pdf", "sha256": hashlib.sha256(content).hexdigest()},
    }
    status, batch = archivist.call(
        "POST",
        "/import-batches",
        {
            "department_id": department_id,
            "label": "Recovery drill archive",
            "manifest": {"schema": "researchmap-import-v1", "records": [record]},
        },
        key="drill-import-batch",
    )
    expect(status, 201, batch)
    [staged] = batch["records"]
    status, uploaded = archivist.call(
        "POST",
        f"/import-records/{staged['id']}/file",
        form=("heating.pdf", "application/pdf", content),
    )
    expect(status, 200, uploaded)

    def validated() -> Any:
        status, current = archivist.call("POST", f"/import-batches/{batch['id']}/validation")
        if status != 200:
            return None
        states = {item["status"] for item in current["records"]}
        return current if states == {"VALID"} else None

    wait("the import scan and validation", validated)
    coordinator = Actor("coordinator")
    status, decided = coordinator.call(
        "POST",
        f"/import-batches/{batch['id']}/decisions",
        {"outcome": "APPROVED", "rationale": "Approved for the recovery drill."},
        key="drill-import-approval",
    )
    expect(status, 201, decided)
    status, committed = archivist.call("POST", f"/import-batches/{batch['id']}/commit")
    expect(status, {200, 201}, committed)
    return {"import_batch_id": batch["id"], "sha256": hashlib.sha256(content).hexdigest()}


def main() -> None:
    work = submitted_work()
    imported = imported_work(work["department_id"])
    print(json.dumps({"status": "seeded", "submitted": work, "imported": imported}))


if __name__ == "__main__":
    main()
