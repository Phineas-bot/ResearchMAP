"""Research outputs and workflow-linked submission requirements (RM-030)."""

import os
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from api_support import API, body, csrf, error_without_request_id
from conftest import BACKEND_ROOT, AppFactory
from fastapi.testclient import TestClient
from research_support import Actor, approved_work, grant, moved, person, reviewed, science
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from submission_support import submitted

from app.documents_submissions.jobs import submission_outbox_handlers
from app.documents_submissions.requirements import materialize
from app.documents_submissions.storage import SubmissionFileStore
from app.governance_audit.public import audit_trail
from app.identity.public import utc_now
from app.organization.public import find_department_id
from app.research_lifecycle.events import RESEARCH_WORK_CREATED
from app.system.work import OutboxEvent, outbox_events, relay_outbox

pytestmark = pytest.mark.postgres

REASON = "Add the missing ethics approval letter."


def relay(database: Engine) -> None:
    relay_outbox(database, submission_outbox_handlers(), batch_size=200)


def prepared_work(
    app_factory: AppFactory, database: Engine, research_type: str = "BSC_PROJECT"
) -> str:
    work_id = approved_work(app_factory, research_type)
    relay(database)
    return work_id


def deliverables(actor: Actor, work_id: str) -> dict[str, Any]:
    response = actor.client.get(f"{API}/research-works/{work_id}/submissions")
    assert response.status_code == 200, response.text
    return body(response)


def states(actor: Actor, work_id: str) -> dict[str, str]:
    return {
        item["requirement"]["code"]: item["state"] for item in deliverables(actor, work_id)["items"]
    }


def next_up(actor: Actor, work_id: str) -> list[str]:
    return [
        item["requirement"]["code"]
        for item in deliverables(actor, work_id)["items"]
        if item["is_next"]
    ]


def add_output(
    actor: Actor,
    work_id: str,
    output_type: str,
    title: str = "Sensor dataset",
    key: str | None = None,
    **extra: Any,
) -> Any:
    return actor.client.post(
        f"{API}/research-works/{work_id}/outputs",
        json={"output_type": output_type, "title": title, **extra},
        headers=csrf(actor.me) | {"Idempotency-Key": key or uuid4().hex},
    )


def count(database: Engine, table: str, work_id: str) -> int:
    with database.connect() as connection:
        return connection.execute(
            text(f"SELECT count(*) FROM {table} WHERE research_work_id = :work"), {"work": work_id}
        ).scalar_one()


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


def assign(
    app_factory: AppFactory, work_id: str, role: str, user_id: UUID, revision: int = 0
) -> None:
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    response = coordinator.client.post(
        f"{API}/research-works/{work_id}/assignments",
        json={"role": role, "user_id": str(user_id), "team_revision": revision},
        headers=csrf(coordinator.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 201, response.text


def test_the_worker_creates_each_works_requirements_once(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")

    before = deliverables(owner, work_id)
    relay(database)
    after = deliverables(owner, work_id)
    with database.begin() as connection:
        again = materialize(connection, UUID(work_id), now=utc_now())

    assert (before["prepared"], before["items"]) == (False, [])
    assert before["upload_policy"] == {"max_bytes": 256 * 1024, "allowed_types": ["pdf", "docx"]}
    assert after["prepared"] is True
    assert [
        (item["requirement"], item["stage"]["name"], item["state"]) for item in after["items"]
    ] == [
        ({"code": "DRAFT_REPORT", "label": "Draft report"}, "Draft submission", "UPCOMING"),
        ({"code": "FINAL_REPORT", "label": "Final report"}, "Final submission", "UPCOMING"),
    ]
    assert all(item["versions"] == [] for item in after["items"])
    assert all(item["submitted_version_id"] is None for item in after["items"])
    assert again == 0
    assert count(database, "submissions", work_id) == 2
    with pytest.raises(IntegrityError), database.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO submissions"
                " (id, research_work_id, requirement_definition_id, created_at)"
                " SELECT gen_random_uuid(), research_work_id, requirement_definition_id, now()"
                " FROM submissions WHERE research_work_id = :work LIMIT 1"
            ),
            {"work": work_id},
        )


def test_worker_failures_are_retried_and_recorded(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    calls = {"count": 0}

    def flaky(connection: Any, event: OutboxEvent) -> None:
        calls["count"] += 1
        raise RuntimeError("storage briefly unavailable")

    relay_outbox(database, {RESEARCH_WORK_CREATED: flaky}, batch_size=200)
    with database.connect() as connection:
        failed = (
            connection.execute(
                select(outbox_events).where(outbox_events.c.event_type == RESEARCH_WORK_CREATED)
            )
            .mappings()
            .one()
        )
    assert calls["count"] == 1
    assert failed["published_at"] is None
    assert failed["publish_attempts"] == 1
    # The outbox records the error type only, never its message.
    assert failed["last_error"] == "RuntimeError"
    assert count(database, "submissions", work_id) == 0

    later = utc_now() + timedelta(hours=1)
    relay_outbox(database, submission_outbox_handlers(), now=lambda: later, batch_size=200)
    assert count(database, "submissions", work_id) == 2


def test_bsc_requirement_states_follow_the_workflow(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    supervisor: UUID,
    submission_store: SubmissionFileStore,
) -> None:
    grant(
        app_factory, people["mathematician"], "faculty_administrator", faculty_id=science(database)
    )
    work_id = prepared_work(app_factory, database)
    owner = Actor(app_factory(), "researcher")
    assign(app_factory, work_id, "supervisor", supervisor)
    sam = Actor(app_factory(), "sam")
    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")

    assert next_up(owner, work_id) == []
    moved(owner, work_id, "START_DRAFT_SUBMISSION", 0)
    assert states(owner, work_id) == {"DRAFT_REPORT": "MISSING", "FINAL_REPORT": "UPCOMING"}
    assert next_up(owner, work_id) == ["DRAFT_REPORT"]
    submitted(owner, database, submission_store, work_id, "SUBMIT_DRAFT", 1)
    draft = deliverables(owner, work_id)["items"][0]
    assert draft["state"] == "SUBMITTED"
    assert draft["submitted_at"] is not None
    assert draft["submitted_version_id"] == draft["versions"][0]["id"]
    assert next_up(owner, work_id) == []

    reviewed(sam, database, work_id, "REQUEST_SUPERVISOR_CORRECTIONS", 2, REASON)
    reopened = deliverables(owner, work_id)["items"][0]
    assert states(owner, work_id) == {
        "DRAFT_REPORT": "CORRECTIONS_REQUESTED",
        "FINAL_REPORT": "UPCOMING",
    }
    assert reopened["corrections_from"] == "Supervisor review"
    assert next_up(owner, work_id) == ["DRAFT_REPORT"]
    submitted(owner, database, submission_store, work_id, "SUBMIT_CORRECTIONS", 3)
    assert states(owner, work_id)["DRAFT_REPORT"] == "SUBMITTED"

    reviewed(sam, database, work_id, "RECOMMEND_FINAL_SUBMISSION", 4)
    assert states(owner, work_id) == {"DRAFT_REPORT": "SUBMITTED", "FINAL_REPORT": "MISSING"}
    submitted(owner, database, submission_store, work_id, "SUBMIT_FINAL_VERSION", 5)
    # A correction from the final review reopens the final report, not the latest draft.
    reviewed(dean, database, work_id, "REQUEST_FINAL_CORRECTIONS", 6, REASON)
    assert states(owner, work_id) == {
        "DRAFT_REPORT": "SUBMITTED",
        "FINAL_REPORT": "CORRECTIONS_REQUESTED",
    }
    assert deliverables(owner, work_id)["items"][1]["corrections_from"] == "Final review"
    assert next_up(owner, work_id) == ["FINAL_REPORT"]


def test_master_thesis_corrections_map_from_either_review_stage(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    with database.connect() as connection:
        cs = find_department_id(connection, science(database), "CS")
    examiner = person(
        app_factory, "eve", "Eve Examiner", [{"role_code": "supervisor", "department_id": str(cs)}]
    )
    grant(
        app_factory, people["mathematician"], "faculty_administrator", faculty_id=science(database)
    )
    work_id = prepared_work(app_factory, database, "MASTERS_THESIS")
    owner = Actor(app_factory(), "researcher")
    coordinator = Actor(app_factory(), "coordinator")
    assign(app_factory, work_id, "examiner", examiner)
    eve = Actor(app_factory(), "eve")
    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")

    assert states(owner, work_id) == {"MASTER_THESIS": "UPCOMING"}
    moved(owner, work_id, "REQUEST_PROGRESS_REVIEW", 0)
    moved(coordinator, work_id, "APPROVE_PROGRESSION", 1)
    assert states(owner, work_id) == {"MASTER_THESIS": "MISSING"}
    submitted(owner, database, submission_store, work_id, "SUBMIT_DISSERTATION", 2)
    reviewed(eve, database, work_id, "REQUEST_EXAMINER_CORRECTIONS", 3, REASON)
    assert deliverables(owner, work_id)["items"][0]["corrections_from"] == "Examiner review"
    submitted(owner, database, submission_store, work_id, "SUBMIT_CORRECTIONS", 4)
    reviewed(eve, database, work_id, "RECOMMEND_APPROVAL", 5)
    assert states(owner, work_id) == {"MASTER_THESIS": "SUBMITTED"}
    reviewed(dean, database, work_id, "REQUEST_FINAL_CORRECTIONS", 6, REASON)
    assert states(owner, work_id) == {"MASTER_THESIS": "CORRECTIONS_REQUESTED"}
    assert deliverables(owner, work_id)["items"][0]["corrections_from"] == "Final approval"


def test_participants_create_allowed_outputs(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = prepared_work(app_factory, database)
    owner = Actor(app_factory(), "researcher")

    created = add_output(
        owner, work_id, "DATASET", "  Occupancy dataset  ", description="Hourly counts per room."
    )
    listed = body(owner.client.get(f"{API}/research-works/{work_id}/outputs"))
    detail = owner.client.get(f"{API}/research-outputs/{body(created)['id']}")

    assert created.status_code == 201, created.text
    output = body(created)
    assert output["title"] == "Occupancy dataset"
    assert output["created_by"] == {
        "id": str(people["researcher"]),
        "display_name": "Rui Researcher",
    }
    assert listed["items"] == [output]
    assert listed["allowed_types"] == ["ARTICLE", "SOFTWARE", "DATASET", "POSTER", "PRESENTATION"]
    assert listed["can_create"] is True
    assert body(detail) == output
    assert count(database, "research_outputs", work_id) == 1
    with database.connect() as connection:
        [record] = audit_trail(connection, resource_id=UUID(output["id"]))
        event = (
            connection.execute(
                select(outbox_events).where(
                    outbox_events.c.event_type == "documents_submissions.research_output_created"
                )
            )
            .mappings()
            .one()
        )
    assert record.action == "research_output.created"
    assert record.details["output_type"] == "DATASET"
    assert "Occupancy" not in str(event["payload"])

    for output_type in ("THESIS", "DISSERTATION"):
        refused = add_output(owner, work_id, output_type)
        assert refused.status_code == 422, output_type
        assert refused.json()["error"]["details"]["field_errors"] == [
            {"field": "output_type", "message": "Choose an output type this research allows."}
        ]
    assert add_output(owner, work_id, "VIDEO").status_code == 422
    assert add_output(owner, work_id, "ARTICLE", "   ").status_code == 422
    assert count(database, "research_outputs", work_id) == 1


def test_a_masters_work_has_one_thesis_and_retries_are_idempotent(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = prepared_work(app_factory, database, "MASTERS_THESIS")
    owner = Actor(app_factory(), "researcher")
    key = uuid4().hex

    first = add_output(owner, work_id, "THESIS", "Occupancy-aware campus energy", key=key)
    retry = add_output(owner, work_id, "THESIS", "Occupancy-aware campus energy", key=key)
    reused = add_output(owner, work_id, "ARTICLE", "Occupancy-aware campus energy", key=key)
    second = add_output(owner, work_id, "THESIS", "A second thesis")

    assert first.status_code == 201
    assert retry.status_code == 200
    assert body(retry) == body(first)
    assert reused.status_code == 409
    assert reused.json()["error"]["code"] == "idempotency_key_reused"
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "thesis_exists"
    assert count(database, "research_outputs", work_id) == 1
    with pytest.raises(IntegrityError), database.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO research_outputs (id, research_work_id, output_type, title,"
                " created_by, idempotency_key, created_at)"
                " VALUES (gen_random_uuid(), :work, 'THESIS', 'Direct', :user, 'direct-key', now())"
            ),
            {"work": work_id, "user": people["researcher"]},
        )


def test_only_participants_acting_as_researchers_create_outputs(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], supervisor: UUID
) -> None:
    with database.connect() as connection:
        cs = find_department_id(connection, science(database), "CS")
    # Cora coordinates Computer Science and is also a researcher there.
    grant(app_factory, people["coordinator"], "researcher", department_id=str(cs))
    work_id = prepared_work(app_factory, database)
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    member = coordinator.client.post(
        f"{API}/research-works/{work_id}/participants",
        json={"user_id": str(people["coordinator"]), "team_revision": 0},
        headers=csrf(coordinator.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert member.status_code == 201, member.text
    assign(app_factory, work_id, "supervisor", supervisor, revision=1)
    before = count(database, "research_outputs", work_id)

    refused = {
        "coordinator acting as coordinator": coordinator,
        "assigned supervisor": Actor(app_factory(), "sam"),
    }
    for label, actor in refused.items():
        response = add_output(actor, work_id, "ARTICLE")
        assert response.status_code == 403, label
        assert error_without_request_id(response)["code"] == "output_not_permitted"
        assert (
            body(actor.client.get(f"{API}/research-works/{work_id}/outputs"))["can_create"] is False
        )
    assert count(database, "research_outputs", work_id) == before

    as_researcher = Actor(app_factory(), "coordinator").act_as("researcher")
    assert add_output(as_researcher, work_id, "ARTICLE", "Co-written article").status_code == 201


def test_archived_work_takes_no_new_outputs_but_completed_work_does(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    grant(
        app_factory, people["mathematician"], "faculty_administrator", faculty_id=science(database)
    )
    grant(app_factory, people["coordinator"], "research_administrator")
    work_id = prepared_work(app_factory, database, "FACULTY_RESEARCH")
    owner = Actor(app_factory(), "researcher")
    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")
    moved(owner, work_id, "START_OUTPUT_SUBMISSION", 0)
    assert states(owner, work_id) == {"RESEARCH_OUTPUT": "MISSING"}
    submitted(owner, database, submission_store, work_id, "SUBMIT_OUTPUT", 1)
    reviewed(dean, database, work_id, "APPROVE", 2)

    assert add_output(owner, work_id, "ARTICLE", "Follow-up article").status_code == 201
    archivist = Actor(app_factory(), "coordinator").act_as("research_administrator")
    moved(archivist, work_id, "ARCHIVE", 3)
    refused = add_output(owner, work_id, "POSTER", "Late poster")

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "research_work_archived"
    assert body(owner.client.get(f"{API}/research-works/{work_id}/outputs"))["can_create"] is False
    assert states(owner, work_id) == {"RESEARCH_OUTPUT": "SUBMITTED"}


def test_hidden_work_hides_its_outputs_and_submissions(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], client: TestClient
) -> None:
    work_id = prepared_work(app_factory, database)
    owner = Actor(app_factory(), "researcher")
    output_id = body(add_output(owner, work_id, "SOFTWARE", "Sensor firmware"))["id"]
    submission_id = deliverables(owner, work_id)["items"][0]["id"]
    before = count(database, "research_outputs", work_id)

    for actor in (Actor(app_factory(), "mathematician"), Actor(app_factory(), "admin")):
        for response in (
            actor.client.get(f"{API}/research-works/{work_id}/outputs"),
            actor.client.get(f"{API}/research-works/{work_id}/submissions"),
            actor.client.get(f"{API}/research-outputs/{output_id}"),
            actor.client.get(f"{API}/submissions/{submission_id}"),
            add_output(actor, work_id, "ARTICLE"),
        ):
            assert response.status_code == 404, (actor.name, response.text)
            assert error_without_request_id(response)["code"] == "not_found"
    assert client.get(f"{API}/research-works/{work_id}/outputs").status_code == 401
    assert (
        Actor(app_factory(), "researcher")
        .client.get(f"{API}/research-outputs/{uuid4()}")
        .status_code
        == 404
    )
    assert count(database, "research_outputs", work_id) == before

    # The department's coordinator sees them, read-only.
    coordinator = Actor(app_factory(), "coordinator")
    assert [
        item["id"]
        for item in body(coordinator.client.get(f"{API}/research-works/{work_id}/outputs"))["items"]
    ] == [output_id]
    assert (
        body(coordinator.client.get(f"{API}/submissions/{submission_id}"))["requirement"]["code"]
        == "DRAFT_REPORT"
    )


def test_definitions_submissions_and_outputs_are_protected_by_the_database(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = prepared_work(app_factory, database)
    add_output(Actor(app_factory(), "researcher"), work_id, "ARTICLE", "An article")

    for statement in (
        "UPDATE submission_requirements SET label = 'Renamed'",
        "DELETE FROM requirement_corrections",
        "DELETE FROM submissions WHERE research_work_id = :work",
        "DELETE FROM research_outputs WHERE research_work_id = :work",
        "UPDATE research_outputs SET created_by = :user WHERE research_work_id = :work",
    ):
        with pytest.raises(DBAPIError), database.begin() as connection:
            connection.execute(text(statement), {"work": work_id, "user": people["coordinator"]})


def alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", os.environ["TEST_DATABASE_URL"].replace("%", "%%"))
    return config


def test_migration_backfills_the_submissions_of_existing_works(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    works = [approved_work(app_factory), approved_work(app_factory, "MASTERS_THESIS")]
    config = alembic_config()

    command.downgrade(config, "20260930_0009")
    command.upgrade(config, "head")

    owner = Actor(app_factory(), "researcher")
    assert [item["requirement"]["code"] for item in deliverables(owner, works[0])["items"]] == [
        "DRAFT_REPORT",
        "FINAL_REPORT",
    ]
    assert [item["requirement"]["code"] for item in deliverables(owner, works[1])["items"]] == [
        "MASTER_THESIS"
    ]
    relay(database)
    assert count(database, "submissions", works[0]) == 2
    add_output(owner, works[1], "THESIS", "Occupancy-aware campus energy")
    with pytest.raises(RuntimeError, match="research outputs would be lost"):
        command.downgrade(config, "20260930_0009")
