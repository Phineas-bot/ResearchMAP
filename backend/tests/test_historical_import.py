"""Validated historical pilot import (RM-082)."""

import hashlib
from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, body, csrf
from conftest import TEST_EMBEDDER, TEST_PROCESSING_SETTINGS, AppFactory
from research_support import Actor, approved_work, department_of, grant, person, science
from sqlalchemy import Engine, text
from submission_support import docx_bytes, pdf_bytes
from test_metadata_validation import StubParser, pdf_text

from app.documents_submissions.processing_jobs import processing_job_handlers
from app.documents_submissions.storage import SubmissionFileStore
from app.imports import rollback as rollback_module
from app.imports import service
from app.imports.jobs import import_job_handlers
from app.integrations.public import EICAR, FakeScanner
from app.intelligence.embeddings import EmbedderProvider
from app.research_knowledge.graph_adapter import GraphSnapshot
from app.research_knowledge.graph_jobs import graph_job_handlers
from app.research_knowledge.search_jobs import search_job_handlers
from app.system.work import relay_outbox, run_next_job
from app.worker import worker_outbox_handlers

pytestmark = pytest.mark.postgres

RUI = "researcher@researchmap.test"
MIA = "mathematician@researchmap.test"
CORA = "coordinator@researchmap.test"


class MemoryGraph:
    def __init__(self) -> None:
        self.snapshots: dict[UUID, GraphSnapshot] = {}

    def project(self, snapshot: GraphSnapshot) -> None:
        self.snapshots[snapshot.work_id] = snapshot


def document(text_value: str) -> bytes:
    return pdf_bytes(text_value)


def record(source_id: str, content: bytes, **overrides: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "source_id": source_id,
        "research_type": "BSC_PROJECT",
        "title": f"Historical heating study {source_id}",
        "abstract": "Occupancy sensors scheduled heating in teaching buildings.",
        "keywords": ["energy demand"],
        "academic_year": "2019/2020",
        "status": "archived",
        "lead": {"name": "Rui Researcher", "email": RUI},
        "co_researchers": [{"name": "Mia Math", "email": MIA}],
        "supervisor": {"name": "Cora Coordinator", "email": CORA},
        "research_areas": ["Building energy"],
        "document": {
            "filename": f"{source_id}.pdf",
            "sha256": hashlib.sha256(content).hexdigest(),
        },
    }
    value.update(overrides)
    return value


def manifest(*records: dict[str, Any]) -> dict[str, Any]:
    return {"schema": "researchmap-import-v1", "records": list(records)}


@pytest.fixture
def area(database: Engine) -> UUID:
    area_id = uuid4()
    with database.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO research_areas (id, code, name, active, created_at) "
                "VALUES (:id, 'BUILDING-ENERGY', 'Building energy', true, now())"
            ),
            {"id": area_id},
        )
    return area_id


@pytest.fixture
def archivist(app_factory: AppFactory, people: dict[str, UUID]) -> Actor:
    person(app_factory, "archivist", "Ari Archivist", [{"role_code": "research_administrator"}])
    return Actor(app_factory(), "archivist").act_as("research_administrator")


@pytest.fixture
def approver(app_factory: AppFactory, people: dict[str, UUID]) -> Actor:
    return Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")


@pytest.fixture
def staging(submission_store: SubmissionFileStore) -> SubmissionFileStore:
    return SubmissionFileStore(submission_store.root.parent / "import-staging")


def cs(app_factory: AppFactory) -> str:
    return department_of(Actor(app_factory(), "researcher"))


def stage(
    actor: Actor, department_id: str, document_manifest: dict[str, Any], *, key: str | None = None
) -> Any:
    return actor.client.post(
        f"{API}/import-batches",
        json={
            "department_id": department_id,
            "label": "2019 BSc archive",
            "manifest": document_manifest,
        },
        headers=csrf(actor.me) | {"Idempotency-Key": key or uuid4().hex},
    )


def upload(actor: Actor, record_id: str, content: bytes, filename: str = "report.pdf") -> Any:
    return actor.client.post(
        f"{API}/import-records/{record_id}/file",
        files={"file": (filename, content, "application/pdf")},
        headers=csrf(actor.me),
    )


def scan_all(database: Engine, staging: SubmissionFileStore) -> None:
    handlers = import_job_handlers(staging, FakeScanner())
    while run_next_job(database, handlers, worker_id="rm082-scan", lease_seconds=60) is not None:
        pass


def post(actor: Actor, path: str, payload: dict[str, Any] | None = None, **headers: str) -> Any:
    return actor.client.post(f"{API}{path}", json=payload, headers=csrf(actor.me) | headers)


def records_by_source(batch: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["source_id"]: item for item in batch["records"]}


def ready_batch(
    archivist: Actor,
    approver: Actor,
    database: Engine,
    staging: SubmissionFileStore,
    department_id: str,
    contents: dict[str, bytes],
) -> dict[str, Any]:
    """Stage, upload, scan, validate and approve a clean batch."""
    staged = stage(
        archivist,
        department_id,
        manifest(*(record(source, content) for source, content in contents.items())),
    )
    assert staged.status_code == 201, staged.text
    batch = body(staged)
    for source, item in records_by_source(batch).items():
        assert upload(archivist, item["id"], contents[source]).status_code == 200
    scan_all(database, staging)
    validated = post(archivist, f"/import-batches/{batch['id']}/validation")
    assert validated.status_code == 200, validated.text
    assert {item["status"] for item in body(validated)["records"]} == {"VALID"}, body(validated)
    approved = post(
        approver,
        f"/import-batches/{batch['id']}/decisions",
        {"outcome": "APPROVED", "rationale": "The reconciled pilot batch is approved."},
        **{"Idempotency-Key": uuid4().hex},
    )
    assert approved.status_code == 201, approved.text
    return body(approved)


def count(database: Engine, sql: str, **params: Any) -> int:
    with database.connect() as connection:
        return int(connection.execute(text(sql), params).scalar_one())


# Staging and the deterministic report


def test_only_research_administrators_stage_and_the_report_is_deterministic(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    archivist: Actor,
    area: UUID,
    staging: SubmissionFileStore,
) -> None:
    department_id = cs(app_factory)
    good, other = document("Archive report A"), document("Archive report B")
    batch_manifest = manifest(
        record("LEGACY-1", good),
        record(
            "LEGACY-2",
            other,
            lead={"name": "Former Student", "email": "former@alumni.test"},
            research_areas=["Quantum heating"],
        ),
    )

    for outsider, role in (("researcher", "researcher"), ("admin", None)):
        actor = Actor(app_factory(), outsider)
        if role:
            actor = actor.act_as(role)
        refused = stage(actor, department_id, batch_manifest)
        assert refused.status_code == 403, refused.text
        assert body(refused)["error"]["code"] == "import_not_permitted"

    invalid = stage(
        archivist,
        department_id,
        manifest(record("DUP", good), record("DUP", other, title="")),
    )
    assert invalid.status_code == 422
    assert body(invalid)["error"]["code"] == "import_manifest_invalid"
    fields = {item["field"] for item in body(invalid)["error"]["details"]["field_errors"]}
    assert "manifest.records.1.title" in fields

    key = uuid4().hex
    created = stage(archivist, department_id, batch_manifest, key=key)
    retried = stage(archivist, department_id, batch_manifest, key=key)
    assert created.status_code == 201, created.text
    assert retried.status_code == 200 and body(retried)["id"] == body(created)["id"]
    batch = body(created)
    assert batch["state"] == "STAGED"
    assert {item["status"] for item in batch["records"]} == {"PENDING"}
    assert count(database, "SELECT count(*) FROM research_works") == 0

    # Hidden from people without an import role in scope.
    outsider = Actor(app_factory(), "mathematician")
    assert outsider.client.get(f"{API}/import-batches/{batch['id']}").status_code == 404
    assert body(outsider.client.get(f"{API}/import-batches"))["items"] == []

    first = records_by_source(batch)["LEGACY-1"]
    mismatch = upload(archivist, first["id"], other)
    assert mismatch.status_code == 422
    assert body(mismatch)["error"]["code"] == "checksum_mismatch"
    wrong_type = archivist.client.post(
        f"{API}/import-records/{first['id']}/file",
        files={"file": ("notes.txt", b"plain text", "text/plain")},
        headers=csrf(archivist.me),
    )
    assert wrong_type.status_code == 415
    # Historical imports accept PDF only (RM-103).
    word = archivist.client.post(
        f"{API}/import-records/{first['id']}/file",
        files={
            "file": (
                "LEGACY-1.docx",
                docx_bytes("Legacy thesis"),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        headers=csrf(archivist.me),
    )
    assert (word.status_code, body(word)["error"]["code"]) == (415, "pdf_required")
    assert upload(archivist, first["id"], good).status_code == 200
    scan_all(database, staging)

    validated = body(post(archivist, f"/import-batches/{batch['id']}/validation"))
    again = body(post(archivist, f"/import-batches/{batch['id']}/validation"))
    assert validated["state"] == "VALIDATED"
    assert validated["validation_digest"] == again["validation_digest"]
    report = records_by_source(validated)
    assert report["LEGACY-1"]["status"] == "VALID"
    assert report["LEGACY-1"]["research_areas"][0]["area"]["id"] == str(area)
    [lead] = [item for item in report["LEGACY-1"]["people"] if item["role"] == "lead"]
    assert lead["account"]["display_name"] == "Rui Researcher"
    blocked = report["LEGACY-2"]
    assert blocked["status"] == "BLOCKED"
    assert {issue["code"] for issue in blocked["issues"]} == {
        "FILE_MISSING",
        "PERSON_UNRESOLVED",
        "AREA_UNRESOLVED",
    }
    assert validated["dry_run"] == {
        "research_works": 1,
        "documents": 1,
        "co_researchers": 1,
        "supervisors": 1,
        "research_area_links": 1,
        "excluded": 0,
        "blocked": 1,
        "pending": 0,
    }


def test_an_infected_staged_file_blocks_its_record(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    archivist: Actor,
    area: UUID,
    staging: SubmissionFileStore,
) -> None:
    infected = pdf_bytes("Archive") + EICAR
    batch = body(stage(archivist, cs(app_factory), manifest(record("LEGACY-9", infected))))
    [item] = batch["records"]
    assert upload(archivist, item["id"], infected).status_code == 200
    scan_all(database, staging)

    [checked] = body(post(archivist, f"/import-batches/{batch['id']}/validation"))["records"]
    assert checked["file"]["state"] == "INFECTED"
    assert [issue["code"] for issue in checked["issues"]] == ["FILE_INFECTED"]


# Duplicates and unresolved mappings block commit


def test_duplicates_and_unresolved_mappings_block_approval_until_reconciled(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    archivist: Actor,
    approver: Actor,
    area: UUID,
    staging: SubmissionFileStore,
) -> None:
    approved_work(app_factory)  # "Campus energy study (BSC_PROJECT)" already exists in CS.
    shared = document("Same file twice")
    batch = body(
        stage(
            archivist,
            cs(app_factory),
            manifest(
                record("A", shared, title="campus energy study - BSC_PROJECT"),
                record("B", shared, lead={"name": "Ian", "email": "inactive@researchmap.test"}),
                record("C", document("Third"), research_areas=["Energy in buildings"]),
            ),
        )
    )
    items = records_by_source(batch)
    for source in ("A", "B"):
        assert upload(archivist, items[source]["id"], shared).status_code == 200
    assert upload(archivist, items["C"]["id"], document("Third")).status_code == 200
    scan_all(database, staging)
    report = records_by_source(body(post(archivist, f"/import-batches/{batch['id']}/validation")))
    assert {issue["code"] for issue in report["A"]["issues"]} == {
        "EXISTING_TITLE",
        "DUPLICATE_DOCUMENT_IN_BATCH",
    }
    # Inactive accounts never count: imports never revive or create identities.
    assert {issue["code"] for issue in report["B"]["issues"]} == {
        "PERSON_UNRESOLVED",
        "DUPLICATE_DOCUMENT_IN_BATCH",
    }
    assert [issue["code"] for issue in report["C"]["issues"]] == ["AREA_UNRESOLVED"]

    blocked = post(
        approver,
        f"/import-batches/{batch['id']}/decisions",
        {"outcome": "APPROVED", "rationale": "Approving despite the problems."},
        **{"Idempotency-Key": uuid4().hex},
    )
    assert blocked.status_code == 409
    assert body(blocked)["error"]["code"] == "import_batch_blocked"

    def reconcile(source: str, **payload: Any) -> Any:
        return post(archivist, f"/import-records/{items[source]['id']}/reconciliations", payload)

    no_reason = reconcile("A", kind="DUPLICATE", subject="title", decision="NOT_DUPLICATE")
    assert no_reason.status_code == 422
    inactive = reconcile(
        "B",
        kind="PERSON",
        subject="inactive@researchmap.test",
        decision="MAPPED",
        target_id=str(people["inactive"]),
    )
    assert inactive.status_code == 422
    assert (
        reconcile(
            "A",
            kind="DUPLICATE",
            subject="title",
            decision="NOT_DUPLICATE",
            rationale="A different study of the same campus in 2019.",
        ).status_code
        == 201
    )
    assert (
        reconcile(
            "B",
            kind="RECORD",
            subject="record",
            decision="EXCLUDED",
            rationale="Duplicate scan of record A from the old archive.",
        ).status_code
        == 201
    )
    assert (
        reconcile(
            "C",
            kind="RESEARCH_AREA",
            subject="Energy in buildings",
            decision="MAPPED",
            target_id=str(area),
        ).status_code
        == 201
    )
    candidates = archivist.client.get(f"{API}/import-batches/{batch['id']}/people?q=math")
    assert [item["email"] for item in body(candidates)["items"]] == [MIA]

    revalidated = body(post(archivist, f"/import-batches/{batch['id']}/validation"))
    statuses = {item["source_id"]: item["status"] for item in revalidated["records"]}
    assert statuses == {"A": "VALID", "B": "EXCLUDED", "C": "VALID"}
    approved = post(
        approver,
        f"/import-batches/{batch['id']}/decisions",
        {"outcome": "APPROVED", "rationale": "Reconciled pilot batch approved."},
        **{"Idempotency-Key": uuid4().hex},
    )
    assert approved.status_code == 201, approved.text
    assert body(approved)["state"] == "APPROVED"


def test_approval_needs_scope_and_separation_and_any_change_voids_it(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    archivist: Actor,
    area: UUID,
    staging: SubmissionFileStore,
) -> None:
    # The coordinator also administers imports, but cannot approve a batch they staged.
    grant(app_factory, people["coordinator"], "research_administrator")
    content = document("Separation")
    stager = Actor(app_factory(), "coordinator").act_as("research_administrator")
    batch = body(stage(stager, cs(app_factory), manifest(record("S-1", content))))
    [item] = batch["records"]
    upload(stager, item["id"], content)
    scan_all(database, staging)
    post(stager, f"/import-batches/{batch['id']}/validation")

    own = Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")
    decision = {"outcome": "APPROVED", "rationale": "Looks complete and reconciled."}
    refused = post(
        own,
        f"/import-batches/{batch['id']}/decisions",
        decision,
        **{"Idempotency-Key": uuid4().hex},
    )
    assert refused.status_code == 403
    assert body(refused)["error"]["code"] == "import_approval_not_permitted"
    # A coordinator of another department cannot even see it.
    maths = Actor(app_factory(), "mathematician")
    assert maths.client.get(f"{API}/import-batches/{batch['id']}").status_code == 404

    faculty = person(app_factory, "dean", "Dee Dean", [])
    grant(app_factory, faculty, "faculty_administrator", faculty_id=science(database))
    dean = Actor(app_factory(), "dean").act_as("faculty_administrator")
    key = uuid4().hex
    approved = post(
        dean, f"/import-batches/{batch['id']}/decisions", decision, **{"Idempotency-Key": key}
    )
    retried = post(
        dean, f"/import-batches/{batch['id']}/decisions", decision, **{"Idempotency-Key": key}
    )
    assert approved.status_code == 201, approved.text
    assert retried.status_code == 200
    assert body(approved)["approval"]["decided_as_role"] == "faculty_administrator"

    # Any change after approval sends the batch back to validation; commit is refused.
    post(
        stager,
        f"/import-records/{item['id']}/reconciliations",
        {"kind": "RECORD", "subject": "record", "decision": "INCLUDED"},
    )
    refused_commit = post(stager, f"/import-batches/{batch['id']}/commit")
    assert refused_commit.status_code == 409
    assert body(refused_commit)["error"]["code"] == "import_batch_not_approved"
    assert count(database, "SELECT count(*) FROM research_works") == 0


# Commit: provenance, atomicity, retries


def test_commit_checks_research_administrator_before_batch_lookup(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    assert people
    for outsider in ("researcher", "admin"):
        response = post(Actor(app_factory(), outsider), f"/import-batches/{uuid4()}/commit")
        assert response.status_code == 403, response.text
        assert body(response)["error"]["code"] == "import_not_permitted"


def test_commit_creates_provenanced_records_atomically_and_safely_retries(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    archivist: Actor,
    approver: Actor,
    area: UUID,
    staging: SubmissionFileStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    contents = {"P-1": document("Pilot one"), "P-2": document("Pilot two")}
    staged = body(
        stage(
            archivist,
            cs(app_factory),
            manifest(
                record("P-1", contents["P-1"]),
                record(
                    "P-2",
                    contents["P-2"],
                    status="completed",
                    supervisor=None,
                    co_researchers=[],
                    document={
                        "filename": "P-2.pdf",
                        "sha256": hashlib.sha256(contents["P-2"]).hexdigest(),
                    },
                ),
            ),
        )
    )
    items = records_by_source(staged)
    assert upload(archivist, items["P-1"]["id"], contents["P-1"]).status_code == 200
    second = upload(archivist, items["P-2"]["id"], contents["P-2"], filename="P-2.pdf")
    assert second.status_code == 200, second.text
    scan_all(database, staging)
    post(archivist, f"/import-batches/{staged['id']}/validation")
    approved = post(
        approver,
        f"/import-batches/{staged['id']}/decisions",
        {"outcome": "APPROVED", "rationale": "Approved for the department pilot."},
        **{"Idempotency-Key": uuid4().hex},
    )
    assert approved.status_code == 201, approved.text
    batch_id = staged["id"]

    # A failure part-way through leaves nothing behind.
    real = service.import_historical_version
    calls = {"n": 0}

    def failing(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("storage went away")
        return real(*args, **kwargs)

    monkeypatch.setattr(service, "import_historical_version", failing)
    client = archivist.client
    with pytest.raises(RuntimeError):
        client.post(f"{API}/import-batches/{batch_id}/commit", headers=csrf(archivist.me))
    assert count(database, "SELECT count(*) FROM research_works") == 0
    assert count(database, "SELECT count(*) FROM submission_versions") == 0
    assert body(client.get(f"{API}/import-batches/{batch_id}"))["state"] == "APPROVED"
    monkeypatch.setattr(service, "import_historical_version", real)

    committed = post(archivist, f"/import-batches/{batch_id}/commit")
    retried = post(archivist, f"/import-batches/{batch_id}/commit")
    assert committed.status_code == 201, committed.text
    assert retried.status_code == 200
    result = body(committed)
    assert result["state"] == "COMMITTED"
    assert result["committed_by"]["display_name"] == "Ari Archivist"
    assert count(database, "SELECT count(*) FROM research_works") == 2

    with database.connect() as connection:
        works = {
            row.import_reference: row
            for row in connection.execute(
                text(
                    "SELECT id, origin, import_reference, proposal_id, decision_id, status,"
                    " created_by, owner_user_id FROM research_works"
                )
            )
        }
        work = works[f"{batch_id}:P-1"]
        assert (work.origin, work.proposal_id, work.decision_id) == ("IMPORT", None, None)
        assert work.status == "archived"
        assert works[f"{batch_id}:P-2"].status == "completed"
        assert work.owner_user_id == people["researcher"]
        version = connection.execute(
            text(
                "SELECT v.id, v.sha256, v.original_filename, v.uploaded_by, b.workflow_revision,"
                " b.action, scan.status FROM submission_versions v"
                " JOIN submissions s ON s.id = v.submission_id"
                " JOIN submission_bindings b ON b.submission_version_id = v.id"
                " JOIN submission_version_scans scan ON scan.submission_version_id = v.id"
                " WHERE s.research_work_id = :work"
            ),
            {"work": work.id},
        ).one()
        assert version.sha256 == hashlib.sha256(contents["P-1"]).hexdigest()
        assert version.original_filename == "P-1.pdf"
        assert (version.workflow_revision, version.action, version.status) == (
            0,
            "HISTORICAL_IMPORT",
            "CLEAN",
        )
        template = connection.execute(
            text(
                "SELECT t.purpose, s.code FROM workflow_instances i"
                " JOIN workflow_templates t ON t.id = i.template_id"
                " JOIN workflow_stages s ON s.id = i.current_stage_id"
                " WHERE i.research_work_id = :work"
            ),
            {"work": work.id},
        ).one()
        assert tuple(template) == ("HISTORICAL_IMPORT", "ARCHIVED")
        participants = connection.execute(
            text(
                "SELECT user_id, contribution_role FROM research_participants"
                " WHERE research_work_id = :work ORDER BY contribution_role"
            ),
            {"work": work.id},
        ).all()
        assert [tuple(row) for row in participants] == [
            (people["mathematician"], "co_researcher"),
            (people["researcher"], "lead"),
        ]
        area_link = connection.execute(
            text(
                "SELECT research_area_id, validation_state, validated_by, source_type"
                " FROM research_work_areas WHERE research_work_id = :work"
            ),
            {"work": work.id},
        ).one()
        assert area_link.research_area_id == area
        assert (area_link.validation_state, area_link.source_type) == (
            "VERIFIED",
            "HISTORICAL_IMPORT",
        )
        assert area_link.validated_by == people["coordinator"]
        actions = {
            row.action
            for row in connection.execute(
                text("SELECT action FROM audit_records WHERE resource_id IN (:batch, :work)"),
                {"batch": batch_id, "work": work.id},
            )
        }
    assert {
        "import_batch.staged",
        "import_batch.validated",
        "import_batch.approved",
        "import_batch.committed",
        "research_work.imported",
    } <= actions
    # Nothing academic was invented: no proposal, decision or review case.
    for table in ("research_proposals", "proposal_decisions", "submission_review_cases"):
        assert count(database, f"SELECT count(*) FROM {table}") == 0

    # The lead sees the work as imported history, and nothing reopens it for upload.
    lead = Actor(app_factory(), "researcher")
    detail = body(lead.client.get(f"{API}/research-works/{work.id}"))
    assert (detail["origin"], detail["proposal_id"]) == ("IMPORT", None)
    deliverables = body(lead.client.get(f"{API}/research-works/{work.id}/submissions"))
    [historical] = deliverables["items"]
    assert historical["requirement"]["code"] == "HISTORICAL_DOCUMENT"
    assert historical["state"] == "SUBMITTED"
    assert historical["can_upload"] is False


def test_commit_is_refused_when_data_changed_since_approval(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    archivist: Actor,
    approver: Actor,
    area: UUID,
    staging: SubmissionFileStore,
) -> None:
    batch = ready_batch(
        archivist, approver, database, staging, cs(app_factory), {"Q-1": document("Q")}
    )
    with database.begin() as connection:
        connection.execute(
            text("UPDATE users SET status = 'inactive' WHERE id = :id"),
            {"id": people["mathematician"]},
        )

    refused = post(archivist, f"/import-batches/{batch['id']}/commit")

    assert refused.status_code == 409
    assert body(refused)["error"]["code"] == "import_batch_changed"
    assert count(database, "SELECT count(*) FROM research_works") == 0


# Post-commit projection status


def test_post_commit_status_shows_processing_search_and_graph_progress(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    archivist: Actor,
    approver: Actor,
    area: UUID,
    staging: SubmissionFileStore,
    submission_store: SubmissionFileStore,
) -> None:
    batch = ready_batch(
        archivist, approver, database, staging, cs(app_factory), {"G-1": document("Graph")}
    )
    committed = body(post(archivist, f"/import-batches/{batch['id']}/commit"))
    [item] = committed["records"]
    assert item["status"] == "COMMITTED"
    assert item["result"]["processing"] == "QUEUED"
    assert (item["result"]["search"], item["result"]["graph"]) == ("WAITING", "WAITING")

    graph = MemoryGraph()
    jobs = {
        **processing_job_handlers(
            submission_store, StubParser(pdf_text("Graph study")), TEST_PROCESSING_SETTINGS
        ),
        **search_job_handlers(EmbedderProvider(lambda: TEST_EMBEDDER)),
        **graph_job_handlers(graph),
    }
    for _ in range(4):
        relay_outbox(database, worker_outbox_handlers(TEST_PROCESSING_SETTINGS), batch_size=500)
        while run_next_job(database, jobs, worker_id="rm082", lease_seconds=60) is not None:
            pass

    [item] = body(archivist.client.get(f"{API}/import-batches/{batch['id']}"))["records"]
    assert item["result"] == {
        "research_work_id": item["result"]["research_work_id"],
        "submission_version_id": item["result"]["submission_version_id"],
        "processing": "COMPLETE",
        "search": "READY",
        "graph": "SYNCED",
    }
    assert UUID(item["result"]["research_work_id"]) in graph.snapshots
    # Metadata stays a draft until a person decides through RM-033.
    assert count(database, "SELECT count(*) FROM validated_submission_metadata") == 0
    assert count(database, "SELECT count(*) FROM metadata_candidates") > 0


# Compensation and rollback


def test_supersession_keeps_records_and_rollback_is_development_only(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    archivist: Actor,
    approver: Actor,
    area: UUID,
    staging: SubmissionFileStore,
) -> None:
    first = ready_batch(
        archivist, approver, database, staging, cs(app_factory), {"R-1": document("Rollback")}
    )
    post(archivist, f"/import-batches/{first['id']}/commit")

    with pytest.raises(rollback_module.RollbackRefused):
        rollback_module.rollback_batch(database, UUID(first["id"]), environment="production")
    report = rollback_module.rollback_batch(database, UUID(first["id"]), environment="test")
    assert report.research_works == 1
    assert count(database, "SELECT count(*) FROM research_works") == 0
    assert count(database, "SELECT count(*) FROM submission_versions") == 0
    rolled = body(archivist.client.get(f"{API}/import-batches/{first['id']}"))
    assert rolled["state"] == "STAGED"
    assert (
        count(
            database,
            "SELECT count(*) FROM audit_records WHERE action = 'import_batch.rolled_back'",
        )
        == 1
    )

    second = ready_batch(
        archivist, approver, database, staging, cs(app_factory), {"R-2": document("Keep")}
    )
    post(archivist, f"/import-batches/{second['id']}/commit")
    # Once a person acts on an imported work, rollback is refused.
    with database.begin() as connection:
        work_id = connection.execute(text("SELECT id FROM research_works")).scalar_one()
        connection.execute(
            text(
                "INSERT INTO audit_records (id, occurred_at, actor_user_id, actor_role, action,"
                " resource_type, resource_id, details) VALUES (gen_random_uuid(),"
                " now() + interval '1 minute', :actor, 'researcher', 'research_work.viewed',"
                " 'research_work', :work, '{}')"
            ),
            {"actor": people["researcher"], "work": work_id},
        )
    with pytest.raises(rollback_module.RollbackRefused):
        rollback_module.rollback_batch(database, UUID(second["id"]), environment="test")

    short = post(archivist, f"/import-batches/{second['id']}/supersession", {"rationale": "No"})
    assert short.status_code == 422
    superseded = post(
        archivist,
        f"/import-batches/{second['id']}/supersession",
        {"rationale": "Replaced by the corrected 2020 archive batch."},
    )
    assert superseded.status_code == 200, superseded.text
    assert body(superseded)["state"] == "SUPERSEDED"
    assert count(database, "SELECT count(*) FROM research_works") == 1
