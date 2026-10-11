"""Shared helpers for tests that drive ResearchWorks through the API as seeded users."""

from typing import Any
from uuid import UUID, uuid4

from api_support import API, PASSWORD, body, csrf, current_semester, sign_in
from conftest import AppFactory
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.organization.public import find_faculty_id
from app.system.work import relay_outbox
from app.worker import worker_outbox_handlers


class Actor:
    """A signed-in client and its current session description."""

    def __init__(self, client: TestClient, name: str) -> None:
        self.client = client
        self.name = name
        self.me = sign_in(client, name)
        # Sign-in resumes the last role used (RM-094); an Actor starts in the person's
        # first role, so a test's earlier act_as never leaks into a later sign-in.
        first = self.me["roles"][0] if self.me["roles"] else None
        if first is not None and self.me["active_role"]["assignment_id"] != first["assignment_id"]:
            response = client.put(
                f"{API}/me/active-role",
                json={"assignment_id": first["assignment_id"]},
                headers=csrf(self.me),
            )
            assert response.status_code == 200, response.text
            self.me = body(response)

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


def reviewed(
    actor: Actor,
    database: Engine,
    work_id: str,
    action: str,
    revision: int,
    comment: str | None = None,
):
    """Drive an academic review through its exact-version decision endpoint."""
    outcomes = {
        "RECOMMEND_FINAL_SUBMISSION": "APPROVE",
        "RECOMMEND_APPROVAL": "APPROVE",
        "GIVE_FINAL_APPROVAL": "APPROVE",
        "APPROVE": "APPROVE",
        "REQUEST_SUPERVISOR_CORRECTIONS": "REQUEST_CORRECTIONS",
        "REQUEST_EXAMINER_CORRECTIONS": "REQUEST_CORRECTIONS",
        "REQUEST_FINAL_CORRECTIONS": "REQUEST_CORRECTIONS",
        "REQUEST_FACULTY_CORRECTIONS": "REQUEST_CORRECTIONS",
    }
    relay_outbox(database, worker_outbox_handlers(), batch_size=200)
    queue = actor.client.get(f"{API}/submission-reviews")
    assert queue.status_code == 200, queue.text
    review = next(
        item
        for item in body(queue)["items"]
        if item["research_work"]["id"] == work_id
        and item["workflow"]["revision"] == revision
        and item["can_decide"]
    )
    response = actor.client.post(
        f"{API}/submission-reviews/{review['id']}/decisions",
        json={
            "outcome": outcomes[action],
            "rationale": comment or "The exact submitted evidence supports this decision.",
            "workflow_revision": revision,
        },
        headers=csrf(actor.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 201, response.text
    return body(actor.workflow(work_id))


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
    semester_id: str | None = None,
) -> str:
    """A proposal of this type, submitted by the owner and approved by the coordinator."""
    author = Actor(app_factory(), owner)
    created = author.client.post(
        f"{API}/proposals",
        json={
            "research_type": research_type,
            "semester_id": semester_id or current_semester(author.client),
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


NEW_PASSWORD_STEP = "temporary-password-1"


def person(app_factory: AppFactory, local: str, name: str, grants: list[dict[str, Any]]) -> UUID:
    """A new active user with these role grants, signed in once to set their password."""
    admin = Actor(app_factory(), "admin")
    created = admin.client.post(
        f"{API}/admin/users",
        json={
            "email": f"{local}@researchmap.test",
            "display_name": name,
            "temporary_password": NEW_PASSWORD_STEP,
        },
        headers=csrf(admin.me),
    )
    assert created.status_code == 201, created.text
    user_id = UUID(body(created)["id"])
    for payload in grants:
        granted = admin.client.post(
            f"{API}/admin/users/{user_id}/role-assignments", json=payload, headers=csrf(admin.me)
        )
        assert granted.status_code in {200, 201}, granted.text
    newcomer = app_factory()
    me = sign_in(newcomer, local, NEW_PASSWORD_STEP)
    changed = newcomer.post(
        f"{API}/auth/password",
        json={"current_password": NEW_PASSWORD_STEP, "new_password": PASSWORD},
        headers=csrf(me),
    )
    assert changed.status_code == 204, changed.text
    return user_id
