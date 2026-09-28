"""ResearchWork workflows: versioned templates and authorized transitions (RM-024)."""

import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from api_support import API, body, csrf, error_without_request_id, sign_in
from conftest import BACKEND_ROOT, AppFactory
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.governance_audit.public import audit_trail
from app.identity.public import utc_now
from app.organization.public import create_faculty, find_department_id, find_faculty_id
from app.research_lifecycle.tables import (
    workflow_stages,
    workflow_templates,
    workflow_transitions,
)
from app.system.work import outbox_events

pytestmark = pytest.mark.postgres

POLICY = "v1-implementation-policies@2026-09-21"
REASON = "Add the missing ethics approval letter."
STAGES = {
    "BSC_PROJECT": [
        "ACTIVE_RESEARCH",
        "DRAFT_SUBMISSION",
        "SUPERVISOR_REVIEW",
        "CORRECTIONS",
        "FINAL_SUBMISSION",
        "FINAL_REVIEW",
        "COMPLETED",
        "ARCHIVED",
    ],
    "MASTERS_THESIS": [
        "ACTIVE_RESEARCH",
        "PROGRESS_REVIEW",
        "DISSERTATION_SUBMISSION",
        "EXAMINER_REVIEW",
        "CORRECTIONS",
        "FINAL_APPROVAL",
        "COMPLETED",
        "ARCHIVED",
    ],
    "FACULTY_RESEARCH": [
        "ACTIVE_RESEARCH",
        "OUTPUT_SUBMISSION",
        "FACULTY_REVIEW",
        "CORRECTIONS",
        "COMPLETED",
        "ARCHIVED",
    ],
}


class Actor:
    """A signed-in client and its current session description."""

    def __init__(self, client: TestClient, name: str) -> None:
        self.client = client
        self.name = name
        self.me = sign_in(client, name)

    def act_as(self, role_code: str, department: str | None = None) -> "Actor":
        self.me = sign_in(self.client, self.name)
        assignment = next(
            role["assignment_id"]
            for role in self.me["roles"]
            if role["role_code"] == role_code
            and (department is None or role["scope"]["department"]["code"] == department)
        )
        response = self.client.put(
            f"{API}/me/active-role", json={"assignment_id": assignment}, headers=csrf(self.me)
        )
        assert response.status_code == 200, response.text
        return self

    def workflow(self, work_id: str) -> Any:
        return self.client.get(f"{API}/research-works/{work_id}/workflow")

    def move(
        self,
        work_id: str,
        action: str,
        revision: int,
        comment: str | None = None,
        key: str | None = None,
    ) -> Any:
        payload: dict[str, Any] = {"action": action, "workflow_revision": revision}
        if comment is not None:
            payload["comment"] = comment
        return self.client.post(
            f"{API}/research-works/{work_id}/transitions",
            json=payload,
            headers=csrf(self.me) | {"Idempotency-Key": key or uuid4().hex},
        )


def moved(actor: Actor, work_id: str, action: str, revision: int, comment: str | None = None):
    response = actor.move(work_id, action, revision, comment)
    assert response.status_code == 201, response.text
    return body(response)


def grant(
    app_factory: AppFactory,
    user_id: UUID,
    role_code: str,
    *,
    department_id: str | None = None,
    faculty_id: UUID | None = None,
) -> None:
    admin = Actor(app_factory(), "admin")
    payload: dict[str, Any] = {"role_code": role_code}
    if department_id is not None:
        payload["department_id"] = department_id
    if faculty_id is not None:
        payload["faculty_id"] = str(faculty_id)
    response = admin.client.post(
        f"{API}/admin/users/{user_id}/role-assignments", json=payload, headers=csrf(admin.me)
    )
    assert response.status_code in {200, 201}, response.text


def science(database: Engine) -> UUID:
    with database.connect() as connection:
        found = find_faculty_id(connection, "SCI")
    assert found is not None
    return found


def department_of(actor: Actor) -> str:
    return str(actor.me["active_role"]["scope"]["department"]["id"])


def approved_work(
    app_factory: AppFactory,
    research_type: str = "BSC_PROJECT",
    owner: str = "researcher",
    department: str = "CS",
) -> str:
    """A proposal of this type, submitted by the owner and approved by the coordinator."""
    author = Actor(app_factory(), owner)
    created = author.client.post(
        f"{API}/proposals",
        json={
            "research_type": research_type,
            "title": f"Campus energy study ({research_type})",
            "abstract": "Campus buildings use most of the university's energy.",
            "keywords": ["energy demand"],
            "methodology_summary": "Six-week deployment of 40 sensor nodes.",
        },
        headers=csrf(author.me),
    )
    assert created.status_code == 201, created.text
    proposal = body(created)
    submitted = author.client.post(
        f"{API}/proposals/{proposal['id']}/submit",
        json={"base_version_number": 1},
        headers=csrf(author.me),
    )
    assert submitted.status_code == 200, submitted.text
    reviewer = Actor(app_factory(), "coordinator").act_as("department_coordinator", department)
    decision = reviewer.client.post(
        f"{API}/proposal-versions/{proposal['current_revision']['id']}/reviews",
        json={"decision": "approve"},
        headers=csrf(reviewer.me),
    )
    assert decision.status_code == 201, decision.text
    return str(body(decision)["research_work"]["id"])


def counts(database: Engine, work_id: str) -> tuple[int, int, int]:
    """The work's workflow history, audit records and events."""
    with database.connect() as connection:
        return (
            connection.execute(
                text(
                    "SELECT count(*) FROM workflow_history h"
                    " JOIN workflow_instances i ON i.id = h.instance_id"
                    " WHERE i.research_work_id = :work"
                ),
                {"work": work_id},
            ).scalar_one(),
            connection.execute(
                text("SELECT count(*) FROM audit_records WHERE resource_id = :work"),
                {"work": work_id},
            ).scalar_one(),
            connection.execute(
                text("SELECT count(*) FROM outbox_events WHERE aggregate_id = :work"),
                {"work": work_id},
            ).scalar_one(),
        )


@pytest.mark.parametrize("research_type", list(STAGES))
def test_each_research_type_starts_on_its_active_template_version(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], research_type: str
) -> None:
    work_id = approved_work(app_factory, research_type)
    owner = Actor(app_factory(), "researcher")

    response = owner.workflow(work_id)

    assert response.status_code == 200, response.text
    workflow = body(response)
    assert workflow["template"]["research_type"] == research_type
    assert workflow["template"]["version"] == 1
    assert workflow["template"]["status"] == "active"
    assert workflow["template"]["policy_version"] == POLICY
    assert [stage["code"] for stage in workflow["stages"]] == STAGES[research_type]
    assert workflow["current_stage"]["code"] == "ACTIVE_RESEARCH"
    assert workflow["revision"] == 0
    assert workflow["work_status"] == "active"
    [started] = workflow["history"]
    assert started["action"] is None
    assert started["from_stage"] is None
    assert started["to_stage"]["code"] == "ACTIVE_RESEARCH"
    assert started["actor"]["id"] == str(people["coordinator"])
    assert started["actor_role"] == "department_coordinator"
    with database.connect() as connection:
        instances = connection.execute(
            text("SELECT count(*) FROM workflow_instances WHERE research_work_id = :id"),
            {"id": work_id},
        ).scalar_one()
        created = next(
            record
            for record in audit_trail(connection, resource_id=UUID(work_id))
            if record.action == "research_work.created"
        )
    assert instances == 1
    assert created.details["workflow_template_version"] == 1
    assert created.details["workflow_stage"] == "ACTIVE_RESEARCH"


def test_owner_performs_an_allowed_transition_and_sees_the_new_stage(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    assert [action["code"] for action in body(owner.workflow(work_id))["actions"]] == [
        "START_DRAFT_SUBMISSION"
    ]

    response = owner.move(work_id, "START_DRAFT_SUBMISSION", 0, "  Chapters one to three.  ")

    assert response.status_code == 201, response.text
    workflow = body(response)
    assert workflow["current_stage"]["code"] == "DRAFT_SUBMISSION"
    assert workflow["revision"] == 1
    assert [action["code"] for action in workflow["actions"]] == ["SUBMIT_DRAFT"]
    latest = workflow["history"][0]
    assert latest["action"] == {"code": "START_DRAFT_SUBMISSION", "label": "Start draft submission"}
    assert latest["from_stage"]["code"] == "ACTIVE_RESEARCH"
    assert latest["to_stage"]["code"] == "DRAFT_SUBMISSION"
    assert latest["actor"] == {"id": str(people["researcher"]), "display_name": "Rui Researcher"}
    assert latest["actor_role"] == "researcher"
    assert latest["comment"] == "Chapters one to three."
    assert [stage["state"] for stage in workflow["stages"]][:3] == ["done", "current", "upcoming"]
    assert body(owner.workflow(work_id)) == workflow

    with database.connect() as connection:
        record = audit_trail(connection, resource_id=UUID(work_id))[-1]
        event = (
            connection.execute(
                select(outbox_events)
                .where(outbox_events.c.event_type == "research_lifecycle.workflow_transitioned")
                .where(outbox_events.c.aggregate_id == UUID(work_id))
            )
            .mappings()
            .one()
        )
    assert record.action == "research_work.transitioned"
    assert record.actor_user_id == people["researcher"]
    assert record.actor_role == "researcher"
    assert dict(record.details) | {"workflow_instance_id": None, "template_id": None} == {
        "workflow_instance_id": None,
        "template_id": None,
        "template_version": 1,
        "research_type": "BSC_PROJECT",
        "action": "START_DRAFT_SUBMISSION",
        "previous_stage": "ACTIVE_RESEARCH",
        "next_stage": "DRAFT_SUBMISSION",
        "previous_revision": 0,
        "revision": 1,
        "previous_work_status": "active",
        "work_status": "active",
        "department_id": department_of(owner),
        "faculty_id": record.details["faculty_id"],
        "policy_version": POLICY,
        "comment_recorded": True,
    }
    assert event["payload"]["to_stage"] == "DRAFT_SUBMISSION"
    assert event["payload"]["revision"] == 1
    assert "Chapters" not in str(event["payload"])


def test_research_work_detail_shows_its_provenance_to_each_audience(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory, "MASTERS_THESIS")
    owner = Actor(app_factory(), "researcher")
    coordinator = Actor(app_factory(), "coordinator")

    detail = body(owner.client.get(f"{API}/research-works/{work_id}"))
    seen_by_coordinator = body(coordinator.client.get(f"{API}/research-works/{work_id}"))

    assert detail["title"] == "Campus energy study (MASTERS_THESIS)"
    assert detail["research_type"] == "MASTERS_THESIS"
    assert detail["status"] == "active"
    assert detail["owner"] == {"id": str(people["researcher"]), "display_name": "Rui Researcher"}
    assert detail["department"]["code"] == "CS"
    assert detail["proposal_version_number"] == 1
    assert detail["audience"] == "owner"
    assert seen_by_coordinator["audience"] == "department_coordinator"


@pytest.mark.parametrize(
    ("actor_name", "action", "revision", "status", "code"),
    [
        # The coordinator has no authority over owner steps.
        ("coordinator", "START_DRAFT_SUBMISSION", 0, 403, "workflow_action_not_permitted"),
        # The owner cannot give final approval.
        ("researcher", "GIVE_FINAL_APPROVAL", 0, 403, "workflow_action_not_permitted"),
        # A valid owner step that does not leave the current stage.
        ("researcher", "SUBMIT_DRAFT", 0, 409, "workflow_transition_not_allowed"),
        ("researcher", "START_DRAFT_SUBMISSION", 3, 409, "workflow_revision_changed"),
        ("researcher", "PUBLISH", 0, 422, "transition_invalid"),
    ],
)
def test_invalid_role_or_state_transitions_write_nothing(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    actor_name: str,
    action: str,
    revision: int,
    status: int,
    code: str,
) -> None:
    work_id = approved_work(app_factory)
    actor = Actor(app_factory(), actor_name)
    before = counts(database, work_id)

    response = actor.move(work_id, action, revision)

    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code
    assert counts(database, work_id) == before
    workflow = body(Actor(app_factory(), "researcher").workflow(work_id))
    assert workflow["current_stage"]["code"] == "ACTIVE_RESEARCH"
    assert workflow["revision"] == 0


def test_supervisor_stages_wait_for_an_assignment_nobody_can_bypass(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    moved(owner, work_id, "START_DRAFT_SUBMISSION", 0)
    workflow = moved(owner, work_id, "SUBMIT_DRAFT", 1)
    coordinator = Actor(app_factory(), "coordinator")
    before = counts(database, work_id)

    attempts = [
        owner.move(work_id, "RECOMMEND_FINAL_SUBMISSION", 2),
        coordinator.move(work_id, "REQUEST_SUPERVISOR_CORRECTIONS", 2, REASON),
    ]

    assert workflow["current_stage"]["code"] == "SUPERVISOR_REVIEW"
    assert workflow["waiting_for"] == {"responsible": "supervisor", "awaiting_assignment": True}
    assert workflow["actions"] == []
    assert body(coordinator.workflow(work_id))["actions"] == []
    for response in attempts:
        assert response.status_code == 403, response.text
        assert error_without_request_id(response) == {
            "code": "workflow_action_not_permitted",
            "message": "This step needs an assigned supervisor. Assignments are not available yet.",
            "details": {"awaiting_assignment": "supervisor"},
        }
    # A supervisor role without an assignment cannot even see the work.
    assert (
        Actor(app_factory(), "researcher").act_as("supervisor").workflow(work_id).status_code == 404
    )
    assert counts(database, work_id) == before


def test_revision_counter_refuses_requests_after_the_workflow_returns_to_a_stage(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory, "MASTERS_THESIS")
    owner = Actor(app_factory(), "researcher")
    coordinator = Actor(app_factory(), "coordinator")
    moved(owner, work_id, "REQUEST_PROGRESS_REVIEW", 0)

    missing_comment = coordinator.move(work_id, "CONTINUE_RESEARCH", 1, "   too short ")
    returned = moved(coordinator, work_id, "CONTINUE_RESEARCH", 1, REASON)
    stale = owner.move(work_id, "REQUEST_PROGRESS_REVIEW", 0)

    assert missing_comment.status_code == 422
    assert missing_comment.json()["error"]["details"]["field_errors"] == [
        {"field": "comment", "message": "Explain this step in at least 10 characters."}
    ]
    assert returned["current_stage"]["code"] == "ACTIVE_RESEARCH"
    assert returned["revision"] == 2
    assert returned["history"][0]["comment"] == REASON
    assert stale.status_code == 409
    assert error_without_request_id(stale) == {
        "code": "workflow_revision_changed",
        "message": (
            "The workflow changed after you opened it. Check the current stage and try again."
        ),
        "details": {"current_revision": 2, "current_stage": "ACTIVE_RESEARCH"},
    }
    assert moved(owner, work_id, "REQUEST_PROGRESS_REVIEW", 2)["revision"] == 3


def test_idempotent_retry_returns_the_recorded_transition_and_reuse_conflicts(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    other_work = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    key = uuid4().hex

    first = owner.move(work_id, "START_DRAFT_SUBMISSION", 0, "Ready.", key=key)
    retry = owner.move(work_id, "START_DRAFT_SUBMISSION", 0, "  Ready.\r\n", key=key)
    after_retry = counts(database, work_id)
    reused = [
        owner.move(work_id, "START_DRAFT_SUBMISSION", 0, "Different comment.", key=key),
        owner.move(work_id, "SUBMIT_DRAFT", 1, "Ready.", key=key),
        owner.move(work_id, "START_DRAFT_SUBMISSION", 1, "Ready.", key=key),
        owner.move(other_work, "START_DRAFT_SUBMISSION", 0, "Ready.", key=key),
    ]
    # Keys belong to one actor: the coordinator's identical key is a separate request.
    coordinator = Actor(app_factory(), "coordinator")

    assert first.status_code == 201, first.text
    assert retry.status_code == 200, retry.text
    assert body(retry)["revision"] == 1
    assert body(retry)["history"] == body(first)["history"]
    for response in reused:
        assert response.status_code == 409, response.text
        assert response.json()["error"]["code"] == "idempotency_key_reused"
    assert counts(database, work_id) == after_retry
    assert coordinator.move(work_id, "SUBMIT_DRAFT", 1, key=key).status_code == 403


def test_concurrent_requests_record_exactly_one_transition(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    owners = [Actor(app_factory(), "researcher") for _ in range(4)]
    key = uuid4().hex

    def same_key(actor: Actor) -> int:
        return actor.move(work_id, "START_DRAFT_SUBMISSION", 0, key=key).status_code

    def fresh_key(actor: Actor) -> int:
        return actor.move(work_id, "SUBMIT_DRAFT", 1).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        retried = sorted(pool.map(same_key, owners[:2]))
    with ThreadPoolExecutor(max_workers=2) as pool:
        raced = sorted(pool.map(fresh_key, owners[2:]))

    assert retried == [200, 201]
    assert raced == [201, 409]
    workflow = body(owners[0].workflow(work_id))
    assert workflow["revision"] == 2
    assert [entry["revision"] for entry in workflow["history"]] == [2, 1, 0]


def install_version_two(database: Engine) -> None:
    """Activate a BSc template version 2, as a reviewed data migration would."""
    now = utc_now()
    template_id = uuid4()
    with database.begin() as connection:
        old = connection.execute(
            select(workflow_templates.c.id).where(
                workflow_templates.c.research_type == "BSC_PROJECT",
                workflow_templates.c.status == "active",
            )
        ).scalar_one()
        connection.execute(
            workflow_templates.update()
            .where(workflow_templates.c.id == old)
            .values(status="retired", retired_at=now)
        )
        connection.execute(
            workflow_templates.insert().values(
                id=template_id,
                research_type="BSC_PROJECT",
                version=2,
                name="BSc project workflow",
                status="active",
                policy_version="v2-test-policy",
                activated_at=now,
            )
        )
        stages = {code: uuid4() for code in ("ACTIVE_RESEARCH", "PROJECT_REPORT", "COMPLETED")}
        connection.execute(
            workflow_stages.insert(),
            [
                {
                    "id": stages[code],
                    "template_id": template_id,
                    "code": code,
                    "name": name,
                    "sequence": sequence,
                    "responsible": responsible,
                    "work_status": status,
                }
                for sequence, (code, name, responsible, status) in enumerate(
                    (
                        ("ACTIVE_RESEARCH", "Active research", "owner", "active"),
                        ("PROJECT_REPORT", "Project report", "owner", "active"),
                        ("COMPLETED", "Completed", None, "completed"),
                    ),
                    start=1,
                )
            ],
        )
        connection.execute(
            workflow_transitions.insert().values(
                id=uuid4(),
                template_id=template_id,
                code="START_REPORT",
                label="Start report",
                from_stage_id=stages["ACTIVE_RESEARCH"],
                to_stage_id=stages["PROJECT_REPORT"],
                comment_required=False,
                sequence=1,
            )
        )


def test_existing_workflows_keep_their_template_version_after_an_update(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    before = approved_work(app_factory)

    install_version_two(database)
    after = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")

    old = body(owner.workflow(before))
    new = body(owner.workflow(after))
    assert old["template"]["version"] == 1
    assert old["template"]["status"] == "retired"
    assert [stage["code"] for stage in old["stages"]] == STAGES["BSC_PROJECT"]
    assert new["template"]["version"] == 2
    assert [stage["code"] for stage in new["stages"]] == [
        "ACTIVE_RESEARCH",
        "PROJECT_REPORT",
        "COMPLETED",
    ]
    # Each workflow keeps following its own version's actions.
    assert moved(owner, before, "START_DRAFT_SUBMISSION", 0)["template"]["version"] == 1
    assert owner.move(after, "START_DRAFT_SUBMISSION", 0).status_code == 422
    assert moved(owner, after, "START_REPORT", 0)["current_stage"]["code"] == "PROJECT_REPORT"


def test_template_versions_cannot_change_once_used(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    approved_work(app_factory)
    with database.connect() as connection:
        template_id, stage_id = connection.execute(
            select(workflow_stages.c.template_id, workflow_stages.c.id)
            .join(workflow_templates, workflow_templates.c.id == workflow_stages.c.template_id)
            .where(
                workflow_templates.c.research_type == "BSC_PROJECT",
                workflow_stages.c.code == "FINAL_REVIEW",
            )
        ).one()

    statements = [
        (
            "UPDATE workflow_stages SET responsible = 'department_coordinator' WHERE id = :stage",
            DBAPIError,
        ),
        ("DELETE FROM workflow_transitions WHERE template_id = :template", DBAPIError),
        ("UPDATE workflow_templates SET name = 'Renamed' WHERE id = :template", DBAPIError),
        ("DELETE FROM workflow_templates WHERE id = :template", DBAPIError),
        (
            "INSERT INTO workflow_stages (id, template_id, code, name, sequence, work_status)"
            " VALUES (gen_random_uuid(), :template, 'EXTRA', 'Extra', 99, 'active')",
            DBAPIError,
        ),
        # A second active version for the same research type.
        (
            "INSERT INTO workflow_templates"
            " (id, research_type, version, name, status, policy_version, activated_at)"
            " VALUES (gen_random_uuid(), 'BSC_PROJECT', 9, 'Other', 'active', 'x', now())",
            IntegrityError,
        ),
    ]
    for statement, error in statements:
        with pytest.raises(error), database.begin() as connection:
            connection.execute(text(statement), {"stage": stage_id, "template": template_id})

    with database.begin() as connection:
        connection.execute(
            text(
                "UPDATE workflow_templates SET status = 'retired', retired_at = now()"
                " WHERE id = :template"
            ),
            {"template": template_id},
        )
    with pytest.raises(DBAPIError), database.begin() as connection:
        connection.execute(
            text(
                "UPDATE workflow_templates SET status = 'active', retired_at = NULL"
                " WHERE id = :template"
            ),
            {"template": template_id},
        )


def test_workflow_history_and_pinning_are_enforced_by_the_database(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    moved(Actor(app_factory(), "researcher"), work_id, "START_DRAFT_SUBMISSION", 0)
    with database.connect() as connection:
        other_template = connection.execute(
            select(workflow_templates.c.id).where(
                workflow_templates.c.research_type == "MASTERS_THESIS"
            )
        ).scalar_one()

    for statement in (
        "UPDATE workflow_history SET comment = 'Rewritten' WHERE instance_id ="
        " (SELECT id FROM workflow_instances WHERE research_work_id = :work)",
        "DELETE FROM workflow_history WHERE instance_id ="
        " (SELECT id FROM workflow_instances WHERE research_work_id = :work)",
        "DELETE FROM workflow_instances WHERE research_work_id = :work",
        "UPDATE workflow_instances SET template_id = :other WHERE research_work_id = :work",
        "UPDATE workflow_instances SET revision = revision + 5 WHERE research_work_id = :work",
    ):
        with pytest.raises(DBAPIError), database.begin() as connection:
            connection.execute(text(statement), {"work": work_id, "other": other_template})
    with pytest.raises(IntegrityError), database.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO workflow_instances"
                " (id, research_work_id, template_id, current_stage_id, revision,"
                " started_at, updated_at)"
                " SELECT gen_random_uuid(), research_work_id, template_id, current_stage_id, 0,"
                " now(), now() FROM workflow_instances WHERE research_work_id = :work"
            ),
            {"work": work_id},
        )


def test_faculty_research_completes_and_is_archived_by_the_right_people(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    grant(
        app_factory, people["mathematician"], "faculty_administrator", faculty_id=science(database)
    )
    grant(app_factory, people["coordinator"], "research_administrator")
    work_id = approved_work(app_factory, "FACULTY_RESEARCH")
    owner = Actor(app_factory(), "researcher")
    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")
    archivist = Actor(app_factory(), "coordinator").act_as("research_administrator")

    assert archivist.workflow(work_id).status_code == 404
    moved(owner, work_id, "START_OUTPUT_SUBMISSION", 0)
    review = moved(owner, work_id, "SUBMIT_OUTPUT", 1)
    assert review["waiting_for"] == {
        "responsible": "faculty_administrator",
        "awaiting_assignment": False,
    }
    assert [action["code"] for action in body(dean.workflow(work_id))["actions"]] == [
        "APPROVE",
        "REQUEST_FACULTY_CORRECTIONS",
    ]
    assert dean.move(work_id, "REQUEST_FACULTY_CORRECTIONS", 2).status_code == 422
    moved(dean, work_id, "REQUEST_FACULTY_CORRECTIONS", 2, REASON)
    moved(owner, work_id, "SUBMIT_CORRECTIONS", 3)
    completed = moved(dean, work_id, "APPROVE", 4)
    assert completed["work_status"] == "completed"
    assert owner.client.get(f"{API}/research-works/{work_id}").json()["status"] == "completed"
    assert body(archivist.workflow(work_id))["actions"][0]["code"] == "ARCHIVE"
    assert dean.move(work_id, "ARCHIVE", 5).status_code == 403

    archived = moved(archivist, work_id, "ARCHIVE", 5)

    assert archived["current_stage"]["code"] == "ARCHIVED"
    assert archived["work_status"] == "archived"
    assert archived["waiting_for"] == {"responsible": None, "awaiting_assignment": False}
    assert archived["actions"] == []
    assert [entry["action"] and entry["action"]["code"] for entry in archived["history"]] == [
        "ARCHIVE",
        "APPROVE",
        "SUBMIT_CORRECTIONS",
        "REQUEST_FACULTY_CORRECTIONS",
        "SUBMIT_OUTPUT",
        "START_OUTPUT_SUBMISSION",
        None,
    ]
    assert [entry["actor_role"] for entry in archived["history"][:2]] == [
        "research_administrator",
        "faculty_administrator",
    ]
    assert [stage["state"] for stage in archived["stages"]] == ["done"] * 5 + ["current"]
    assert body(owner.workflow(work_id))["current_stage"]["code"] == "ARCHIVED"


def test_skipped_stages_are_marked_and_status_follows_the_workflow(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    grant(
        app_factory, people["mathematician"], "faculty_administrator", faculty_id=science(database)
    )
    work_id = approved_work(app_factory, "FACULTY_RESEARCH")
    owner = Actor(app_factory(), "researcher")
    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")
    moved(owner, work_id, "START_OUTPUT_SUBMISSION", 0)
    moved(owner, work_id, "SUBMIT_OUTPUT", 1)

    completed = moved(dean, work_id, "APPROVE", 2)

    states = {stage["code"]: stage["state"] for stage in completed["stages"]}
    assert states["CORRECTIONS"] == "skipped"
    assert states["COMPLETED"] == "current"
    with database.connect() as connection:
        status = connection.execute(
            text("SELECT status FROM research_works WHERE id = :id"), {"id": work_id}
        ).scalar_one()
    assert status == "completed"


def test_staff_act_as_owners_of_their_own_work_but_never_review_it(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    faculty = science(database)
    with database.connect() as connection:
        math = find_department_id(connection, faculty, "MATH")
        computing = find_department_id(connection, faculty, "CS")
    grant(app_factory, people["mathematician"], "faculty_administrator", faculty_id=faculty)
    # Cora also coordinates Mathematics, and Rui also coordinates Computer Science.
    grant(app_factory, people["coordinator"], "department_coordinator", department_id=str(math))
    grant(app_factory, people["researcher"], "department_coordinator", department_id=str(computing))
    dean_work = approved_work(
        app_factory, "FACULTY_RESEARCH", owner="mathematician", department="MATH"
    )
    owner = Actor(app_factory(), "mathematician")
    moved(owner, dean_work, "START_OUTPUT_SUBMISSION", 0)
    moved(owner, dean_work, "SUBMIT_OUTPUT", 1)
    thesis = approved_work(app_factory, "MASTERS_THESIS")
    moved(Actor(app_factory(), "researcher"), thesis, "REQUEST_PROGRESS_REVIEW", 0)
    before = [counts(database, dean_work), counts(database, thesis)]

    as_dean = owner.act_as("faculty_administrator")
    as_coordinator = Actor(app_factory(), "researcher").act_as("department_coordinator")
    refused = [
        as_dean.move(dean_work, "APPROVE", 2),
        as_coordinator.move(thesis, "APPROVE_PROGRESSION", 1),
    ]

    assert body(as_dean.workflow(dean_work))["actions"] == []
    assert body(as_coordinator.workflow(thesis))["actions"] == []
    for response in refused:
        assert response.status_code == 403, response.text
        assert error_without_request_id(response) == {
            "code": "self_review_forbidden",
            "message": (
                "You can't review, recommend or approve your own work. "
                "Another authorized person must do this."
            ),
            "details": {},
        }
    assert [counts(database, dean_work), counts(database, thesis)] == before
    # Another authorized person can: here the coordinator of the thesis' department.
    other = Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")
    assert moved(other, thesis, "APPROVE_PROGRESSION", 1)["current_stage"]["code"] == (
        "DISSERTATION_SUBMISSION"
    )


def test_hidden_work_returns_not_found_to_every_other_viewer(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], client: TestClient
) -> None:
    with database.begin() as connection:
        engineering = create_faculty(
            connection, code="ENG", name="Faculty of Engineering", now=utc_now()
        )
    grant(
        app_factory, people["mathematician"], "faculty_administrator", faculty_id=science(database)
    )
    grant(app_factory, people["coordinator"], "faculty_administrator", faculty_id=engineering.id)
    grant(app_factory, people["coordinator"], "research_administrator")
    work_id = approved_work(app_factory)
    before = counts(database, work_id)

    visible = {
        "owner": Actor(app_factory(), "researcher"),
        "coordinator": Actor(app_factory(), "coordinator"),
        "dean": Actor(app_factory(), "mathematician").act_as("faculty_administrator"),
    }
    hidden = {
        "other department": Actor(app_factory(), "mathematician"),
        "system administrator": Actor(app_factory(), "admin"),
        "unassigned supervisor": Actor(app_factory(), "researcher").act_as("supervisor"),
        "other faculty's dean": Actor(app_factory(), "coordinator").act_as("faculty_administrator"),
        "research administrator before completion": Actor(app_factory(), "coordinator").act_as(
            "research_administrator"
        ),
    }

    for actor in visible.values():
        assert actor.workflow(work_id).status_code == 200
    for label, actor in hidden.items():
        for response in (
            actor.client.get(f"{API}/research-works/{work_id}"),
            actor.workflow(work_id),
            actor.move(work_id, "START_DRAFT_SUBMISSION", 0),
        ):
            assert response.status_code == 404, label
            assert response.json()["error"]["code"] == "not_found"
    assert client.get(f"{API}/research-works/{work_id}/workflow").status_code == 401
    assert Actor(app_factory(), "researcher").workflow(str(uuid4())).status_code == 404
    assert counts(database, work_id) == before


def test_transitions_require_csrf_and_an_idempotency_key(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    url = f"{API}/research-works/{work_id}/transitions"
    payload = {"action": "START_DRAFT_SUBMISSION", "workflow_revision": 0}
    before = counts(database, work_id)

    without_csrf = owner.client.post(url, json=payload, headers={"Idempotency-Key": uuid4().hex})
    without_key = owner.client.post(url, json=payload, headers=csrf(owner.me))
    short_key = owner.client.post(
        url, json=payload, headers=csrf(owner.me) | {"Idempotency-Key": "x"}
    )

    assert without_csrf.status_code == 403
    assert without_csrf.json()["error"]["code"] == "csrf_failed"
    assert without_key.status_code == 422
    assert short_key.status_code == 422
    assert counts(database, work_id) == before


def alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", os.environ["TEST_DATABASE_URL"].replace("%", "%%"))
    return config


def test_migration_attaches_one_workflow_to_existing_research_works(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    works = [approved_work(app_factory, research_type) for research_type in STAGES]
    config = alembic_config()

    command.downgrade(config, "20260928_0007")
    command.upgrade(config, "head")

    owner = Actor(app_factory(), "researcher")
    with database.connect() as connection:
        instances = connection.execute(
            text("SELECT research_work_id, count(*) FROM workflow_instances GROUP BY 1")
        ).all()
    assert sorted(str(work) for work, total in instances if total == 1) == sorted(works)
    for work_id, research_type in zip(works, STAGES, strict=True):
        workflow = body(owner.workflow(work_id))
        assert workflow["template"] == workflow["template"] | {
            "research_type": research_type,
            "version": 1,
        }
        assert workflow["current_stage"]["code"] == "ACTIVE_RESEARCH"
        [started] = workflow["history"]
        assert started["actor"]["id"] == str(people["coordinator"])
        assert started["actor_role"] == "department_coordinator"

    # Once a transition exists, a downgrade would discard it, so it refuses.
    moved(owner, works[0], "START_DRAFT_SUBMISSION", 0)
    with pytest.raises(RuntimeError, match="workflow transitions would be lost"):
        command.downgrade(config, "20260928_0007")
    assert body(owner.workflow(works[0]))["revision"] == 1
