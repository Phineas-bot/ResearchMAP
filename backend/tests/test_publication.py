"""Governed publication requests, decisions, and projections (RM-070)."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from api_support import API, body, csrf
from conftest import BACKEND_ROOT, AppFactory
from research_support import Actor, approved_work, grant, science
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError

from app.documents_submissions.requirements import materialize
from app.documents_submissions.tables import (
    submission_version_scans,
    submission_versions,
    submissions,
)
from app.identity.public import utc_now

pytestmark = pytest.mark.postgres


def add_output(actor: Actor, work_id: str, *, title: str = "Campus occupancy dataset") -> str:
    response = actor.client.post(
        f"{API}/research-works/{work_id}/outputs",
        json={
            "output_type": "DATASET",
            "title": title,
            "description": "Hourly occupancy counts collected for the approved study.",
        },
        headers=csrf(actor.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 201, response.text
    return str(body(response)["id"])


def complete(database: Engine, work_id: str) -> None:
    with database.begin() as connection:
        connection.execute(
            text("UPDATE research_works SET status = 'completed' WHERE id = :work_id"),
            {"work_id": work_id},
        )


def request_publication(
    actor: Actor, output_id: str, *, key: str | None = None, **overrides: Any
) -> Any:
    payload: dict[str, Any] = {
        "metadata_fields": [
            "TITLE",
            "PUBLIC_SUMMARY",
            "RESEARCH_TYPE",
            "OUTPUT_TYPE",
            "FACULTY",
            "DEPARTMENT",
        ],
        "public_summary": "An approved dataset describing campus occupancy patterns.",
        "rights_basis": "The research team owns this dataset and permits institutional release.",
        "full_text_permission": False,
        "source_submission_version_id": None,
        "embargo": {"scope": "NONE", "until": None},
    }
    payload.update(overrides)
    return actor.client.post(
        f"{API}/research-outputs/{output_id}/publication-requests",
        json=payload,
        headers=csrf(actor.me) | {"Idempotency-Key": key or uuid4().hex},
    )


def clean_version(database: Engine, work_id: str, uploader_id: UUID) -> str:
    version_id = uuid4()
    now = utc_now()
    with database.begin() as connection:
        materialize(connection, UUID(work_id), now=now)
        submission_id = connection.execute(
            select(submissions.c.id)
            .where(submissions.c.research_work_id == UUID(work_id))
            .order_by(submissions.c.id)
            .limit(1)
        ).scalar_one()
        connection.execute(
            submission_versions.insert().values(
                id=version_id,
                submission_id=submission_id,
                version_number=1,
                storage_id=uuid4().hex,
                original_filename="approved-report.pdf",
                media_type="application/pdf",
                size_bytes=512,
                sha256="a" * 64,
                uploaded_by=uploader_id,
                uploaded_at=now,
                idempotency_key=uuid4().hex,
            )
        )
        connection.execute(
            submission_version_scans.insert().values(
                submission_version_id=version_id,
                status="CLEAN",
                scanner="test",
                scanner_version="1",
                finding=None,
                scanned_at=now,
            )
        )
    return str(version_id)


def test_approval_atomically_creates_one_allowlisted_projection_and_retry_is_idempotent(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    grant(
        app_factory,
        people["mathematician"],
        "faculty_administrator",
        faculty_id=science(database),
    )
    owner = Actor(app_factory(), "researcher")
    work_id = approved_work(app_factory)
    output_id = add_output(owner, work_id)
    complete(database, work_id)

    requested = request_publication(owner, output_id)
    assert requested.status_code == 201, requested.text
    request = body(requested)
    assert request["state"] == "PENDING"
    assert request["eligibility"] == {
        "eligible": True,
        "work_status": "completed",
        "reason": "ELIGIBLE_COMPLETED_OR_ARCHIVED",
    }
    assert request["file_intent"] == {
        "full_text_permission": False,
        "source_submission_version": None,
    }

    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")
    queue = dean.client.get(f"{API}/publication-requests?state=PENDING")
    assert queue.status_code == 200, queue.text
    assert [item["id"] for item in body(queue)["items"]] == [request["id"]]
    assert body(queue)["items"][0]["rights_basis"] == (
        "The research team owns this dataset and permits institutional release."
    )

    key = uuid4().hex
    decision_payload = {
        "outcome": "APPROVED",
        "rationale": "Rights and eligibility evidence support the requested release.",
    }
    decided = dean.client.post(
        f"{API}/publication-requests/{request['id']}/decisions",
        json=decision_payload,
        headers=csrf(dean.me) | {"Idempotency-Key": key},
    )
    retried = dean.client.post(
        f"{API}/publication-requests/{request['id']}/decisions",
        json=decision_payload,
        headers=csrf(dean.me) | {"Idempotency-Key": key},
    )

    assert decided.status_code == 201, decided.text
    assert retried.status_code == 200, retried.text
    assert body(retried) == body(decided)
    result = body(decided)
    assert result["decision"]["outcome"] == "APPROVED"
    assert result["publication_record"] == {
        "id": result["publication_record"]["id"],
        "public_identifier": result["publication_record"]["public_identifier"],
        "title": "Campus occupancy dataset",
        "public_summary": "An approved dataset describing campus occupancy patterns.",
        "research_type": "BSC_PROJECT",
        "output_type": "DATASET",
        "faculty": "Faculty of Science",
        "department": "Computer Science",
        "authors": [],
        "research_areas": [],
        "full_text_permitted": False,
        "embargo": {"scope": "NONE", "until": None},
        "embargo_released_at": None,
        "withdrawal": None,
        "created_at": result["publication_record"]["created_at"],
    }

    with database.connect() as connection:
        counts = connection.execute(
            text(
                "SELECT "
                "(SELECT count(*) FROM publication_requests), "
                "(SELECT count(*) FROM publication_decisions), "
                "(SELECT count(*) FROM publication_records)"
            )
        ).one()
        events = list(
            connection.execute(
                text(
                    "SELECT event_type, payload FROM outbox_events "
                    "WHERE aggregate_id IN (:request_id, :record_id)"
                ),
                {
                    "request_id": request["id"],
                    "record_id": result["publication_record"]["id"],
                },
            ).mappings()
        )
    assert tuple(counts) == (1, 1, 1)
    assert {event["event_type"] for event in events} == {
        "PUBLICATION_REQUESTED",
        "PUBLICATION_APPROVED",
    }
    assert all(
        set(event["payload"])
        <= {
            "publication_request_id",
            "publication_decision_id",
            "publication_record_id",
            "research_output_id",
            "research_work_id",
            "requested_by",
            "outcome",
        }
        for event in events
    )


def test_request_authorization_eligibility_and_request_idempotency(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    owner = Actor(app_factory(), "researcher")
    work_id = approved_work(app_factory)
    output_id = add_output(owner, work_id)

    too_early = request_publication(owner, output_id)
    assert too_early.status_code == 409
    assert body(too_early)["error"]["code"] == "publication_not_eligible"

    hidden = request_publication(Actor(app_factory(), "mathematician"), output_id)
    assert hidden.status_code == 404
    assert body(hidden)["error"]["code"] == "not_found"

    complete(database, work_id)
    visible_but_not_participant = request_publication(
        Actor(app_factory(), "coordinator").act_as("department_coordinator"),
        output_id,
        rights_basis="",
    )
    assert visible_but_not_participant.status_code == 403
    assert body(visible_but_not_participant)["error"]["code"] == (
        "publication_request_not_permitted"
    )

    key = uuid4().hex
    created = request_publication(owner, output_id, key=key)
    retried = request_publication(owner, output_id, key=key)
    changed = request_publication(
        owner,
        output_id,
        key=key,
        public_summary="A different public summary must not reuse the same key.",
    )
    assert created.status_code == 201
    assert retried.status_code == 200
    assert body(retried) == body(created)
    assert changed.status_code == 409
    assert body(changed)["error"]["code"] == "idempotency_key_reused"


def test_approval_projects_only_the_explicitly_selected_fields(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    grant(
        app_factory,
        people["mathematician"],
        "faculty_administrator",
        faculty_id=science(database),
    )
    owner = Actor(app_factory(), "researcher")
    work_id = approved_work(app_factory)
    output_id = add_output(owner, work_id)
    complete(database, work_id)
    request = body(
        request_publication(
            owner,
            output_id,
            metadata_fields=["TITLE"],
            public_summary=None,
        )
    )
    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")
    response = dean.client.post(
        f"{API}/publication-requests/{request['id']}/decisions",
        json={
            "outcome": "APPROVED",
            "rationale": "The title and rights evidence support this limited release.",
        },
        headers=csrf(dean.me) | {"Idempotency-Key": uuid4().hex},
    )

    assert response.status_code == 201, response.text
    record = body(response)["publication_record"]
    assert record["title"] == "Campus occupancy dataset"
    assert record["public_summary"] is None
    assert record["research_type"] is None
    assert record["output_type"] is None
    assert record["faculty"] is None
    assert record["department"] is None


def test_rejection_creates_no_projection_and_terminal_evidence_is_immutable(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    grant(
        app_factory,
        people["mathematician"],
        "faculty_administrator",
        faculty_id=science(database),
    )
    grant(app_factory, people["coordinator"], "research_administrator")
    owner = Actor(app_factory(), "researcher")
    work_id = approved_work(app_factory)
    output_id = add_output(owner, work_id)
    complete(database, work_id)
    request = body(request_publication(owner, output_id))
    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")

    forbidden_queue = Actor(app_factory(), "admin").client.get(f"{API}/publication-requests")
    research_admin = Actor(app_factory(), "coordinator").act_as("research_administrator")
    forbidden_research_admin_queue = research_admin.client.get(f"{API}/publication-requests")
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    forbidden_decision = coordinator.client.post(
        f"{API}/publication-requests/{request['id']}/decisions",
        json={"outcome": "REJECTED", "rationale": "This actor cannot decide publication."},
        headers=csrf(coordinator.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert forbidden_queue.status_code == 403
    assert forbidden_research_admin_queue.status_code == 403
    assert forbidden_decision.status_code in {403, 404}

    rejected = dean.client.post(
        f"{API}/publication-requests/{request['id']}/decisions",
        json={
            "outcome": "REJECTED",
            "rationale": "The supplied rights evidence does not cover public distribution.",
        },
        headers=csrf(dean.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert rejected.status_code == 201, rejected.text
    assert body(rejected)["publication_record"] is None
    assert body(rejected)["request"]["state"] == "REJECTED"
    with database.connect() as connection:
        assert (
            connection.execute(text("SELECT count(*) FROM publication_records")).scalar_one() == 0
        )
    for statement in (
        "UPDATE publication_requests SET rights_basis = 'changed evidence' WHERE id = :id",
        "DELETE FROM publication_requests WHERE id = :id",
        "UPDATE publication_decisions SET rationale = 'changed rationale' "
        "WHERE publication_request_id = :id",
        "DELETE FROM publication_decisions WHERE publication_request_id = :id",
    ):
        with pytest.raises(DBAPIError), database.begin() as connection:
            connection.execute(text(statement), {"id": request["id"]})


def test_full_text_binds_one_clean_same_work_version_and_future_embargo(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    owner = Actor(app_factory(), "researcher")
    work_id = approved_work(app_factory)
    output_id = add_output(owner, work_id)
    complete(database, work_id)

    missing_source = request_publication(
        owner,
        output_id,
        full_text_permission=True,
        embargo={"scope": "FULL_TEXT", "until": (utc_now() + timedelta(days=30)).isoformat()},
    )
    assert missing_source.status_code == 422
    assert body(missing_source)["error"]["code"] == "publication_request_invalid"

    source_id = clean_version(database, work_id, people["researcher"])
    other_work_id = approved_work(app_factory)
    other_source_id = clean_version(database, other_work_id, people["researcher"])
    wrong_work_source = request_publication(
        owner,
        output_id,
        full_text_permission=True,
        source_submission_version_id=other_source_id,
        embargo={"scope": "NONE", "until": None},
    )
    assert wrong_work_source.status_code == 404
    assert body(wrong_work_source)["error"]["code"] == "not_found"

    past_embargo = request_publication(
        owner,
        output_id,
        full_text_permission=True,
        source_submission_version_id=source_id,
        embargo={"scope": "FULL_TEXT", "until": (utc_now() - timedelta(days=1)).isoformat()},
    )
    assert past_embargo.status_code == 422

    naive_embargo = request_publication(
        owner,
        output_id,
        full_text_permission=True,
        source_submission_version_id=source_id,
        embargo={
            "scope": "FULL_TEXT",
            "until": (utc_now() + timedelta(days=30)).replace(tzinfo=None).isoformat(),
        },
    )
    assert naive_embargo.status_code == 422
    assert body(naive_embargo)["error"]["code"] == "publication_request_invalid"

    future = utc_now() + timedelta(days=30)
    created = request_publication(
        owner,
        output_id,
        full_text_permission=True,
        source_submission_version_id=source_id,
        embargo={"scope": "FULL_TEXT", "until": future.isoformat()},
    )
    assert created.status_code == 201, created.text
    item = body(created)
    assert item["file_intent"]["source_submission_version"] == {
        "id": source_id,
        "version_number": 1,
        "original_filename": "approved-report.pdf",
        "media_type": "application/pdf",
        "sha256": "a" * 64,
        "scan_status": "CLEAN",
    }
    assert item["embargo"]["scope"] == "FULL_TEXT"


def test_concurrent_approvals_resolve_to_one_decision_and_projection(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    grant(
        app_factory,
        people["mathematician"],
        "faculty_administrator",
        faculty_id=science(database),
    )
    owner = Actor(app_factory(), "researcher")
    work_id = approved_work(app_factory)
    output_id = add_output(owner, work_id)
    complete(database, work_id)
    request_id = body(request_publication(owner, output_id))["id"]
    reviewers = [
        Actor(app_factory(), "mathematician").act_as("faculty_administrator") for _ in range(2)
    ]
    decision = {
        "outcome": "APPROVED",
        "rationale": "Rights and eligibility evidence support the requested release.",
    }

    def approve(reviewer: Actor) -> tuple[int, dict[str, Any]]:
        response = reviewer.client.post(
            f"{API}/publication-requests/{request_id}/decisions",
            json=decision,
            headers=csrf(reviewer.me) | {"Idempotency-Key": uuid4().hex},
        )
        return response.status_code, body(response)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(approve, reviewers))

    assert sorted(status_code for status_code, _ in results) == [200, 201]
    assert len({item["decision"]["id"] for _, item in results}) == 1
    assert len({item["publication_record"]["id"] for _, item in results}) == 1
    with database.connect() as connection:
        assert (
            connection.execute(text("SELECT count(*) FROM publication_decisions")).scalar_one() == 1
        )
        assert (
            connection.execute(text("SELECT count(*) FROM publication_records")).scalar_one() == 1
        )


def test_publication_migration_round_trip_and_guarded_rollback(
    monkeypatch: pytest.MonkeyPatch, database: Engine
) -> None:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", os.environ["TEST_DATABASE_URL"].replace("%", "%%"))
    monkeypatch.setenv("RESEARCHMAP_ENV", "test")
    command.downgrade(config, "20261013_0022")
    command.upgrade(config, "head")
    with database.connect() as connection:
        assert (
            connection.execute(
                text("SELECT to_regclass('public.publication_records')")
            ).scalar_one()
            == "publication_records"
        )
