"""Supervisors also examine: one role replaces Supervisor and Reviewer / Examiner (RM-100)."""

import os
from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import pytest
from alembic import command
from alembic.config import Config
from api_support import API, body, csrf
from conftest import BACKEND_ROOT, AppFactory
from research_support import Actor, approved_work, person, reviewed, science
from sqlalchemy import Engine, text
from submission_support import submitted

from app.documents_submissions.jobs import submission_outbox_handlers
from app.documents_submissions.storage import SubmissionFileStore
from app.identity.policy import ROLE_DEFINITIONS, Capability
from app.identity.public import utc_now
from app.organization.public import find_department_id
from app.system.work import relay_outbox
from app.worker import worker_outbox_handlers

pytestmark = pytest.mark.postgres

BEFORE = "20261023_0032"
REVIEWER = uuid5(NAMESPACE_URL, "researchmap:role:reviewer")
SUPERVISOR = uuid5(NAMESPACE_URL, "researchmap:role:supervisor")


def alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", os.environ["TEST_DATABASE_URL"].replace("%", "%%"))
    return config


@pytest.fixture
def migrations() -> Iterator[Config]:
    """Alembic for this test database, returned to head even when the test fails."""
    config = alembic_config()
    yield config
    command.upgrade(config, "head")


def cs_department(database: Engine) -> str:
    with database.connect() as connection:
        return str(find_department_id(connection, science(database), "CS"))


def supervisor(app_factory: AppFactory, database: Engine, local: str, name: str) -> UUID:
    return person(
        app_factory,
        local,
        name,
        [{"role_code": "supervisor", "department_id": cs_department(database)}],
    )


def assign(app_factory: AppFactory, work_id: str, role: str, user_id: UUID, revision: int) -> Any:
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    return coordinator.client.post(
        f"{API}/research-works/{work_id}/assignments",
        json={"role": role, "user_id": str(user_id), "team_revision": revision},
        headers=csrf(coordinator.me) | {"Idempotency-Key": uuid4().hex},
    )


def prepared_work(app_factory: AppFactory, database: Engine, research_type: str) -> str:
    work_id = approved_work(app_factory, research_type)
    relay_outbox(database, submission_outbox_handlers(), batch_size=200)
    return work_id


def view(actor: Actor, key: str) -> list[str]:
    listed = body(actor.client.get(f"{API}/research-works?view={key}&page_size=100"))
    return [item["id"] for item in listed["items"]]


def test_the_reviewer_role_is_gone_and_supervisors_hold_review() -> None:
    assert "reviewer" not in ROLE_DEFINITIONS
    assert ROLE_DEFINITIONS["supervisor"].capabilities == {
        Capability.WORKSPACE_SUPERVISION,
        Capability.WORKSPACE_REVIEW,
    }


def test_granting_the_retired_role_is_refused(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    admin = Actor(app_factory(), "admin")
    response = admin.client.post(
        f"{API}/admin/users/{people['researcher']}/role-assignments",
        json={"role_code": "reviewer", "department_id": cs_department(database)},
        headers=csrf(admin.me),
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "unknown_role"


def test_one_supervisor_can_supervise_and_examine_the_same_work(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    sam = supervisor(app_factory, database, "sam", "Sam Supervisor")
    work_id = prepared_work(app_factory, database, "MASTERS_THESIS")
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")

    assert assign(app_factory, work_id, "supervisor", sam, 0).status_code == 201
    examiners = body(
        coordinator.client.get(f"{API}/research-works/{work_id}/candidates?for=examiner")
    )
    assert str(sam) in [item["id"] for item in examiners["items"]]
    both = assign(app_factory, work_id, "examiner", sam, 1)
    assert both.status_code == 201, both.text
    team = body(coordinator.client.get(f"{API}/research-works/{work_id}/team"))
    held = {(item["role"], item["person"]["id"]) for item in team["assignments"]}
    assert held == {("supervisor", str(sam)), ("examiner", str(sam))}

    owner = Actor(app_factory(), "researcher")
    examiner = Actor(app_factory(), "sam")
    owner.move(work_id, "REQUEST_PROGRESS_REVIEW", 0)
    Actor(app_factory(), "coordinator").move(work_id, "APPROVE_PROGRESSION", 1)
    submitted(owner, database, submission_store, work_id, "SUBMIT_DISSERTATION", 2)
    relay_outbox(database, worker_outbox_handlers(), batch_size=200)

    # The examiner stage waits for Sam, who acts in the Supervisor role.
    assert work_id in view(examiner, "assigned")
    assert work_id in view(examiner, "waiting")
    workflow = reviewed(examiner, database, work_id, "RECOMMEND_APPROVAL", 3)
    assert workflow["current_stage"]["code"] == "FINAL_APPROVAL"
    assert work_id not in view(examiner, "waiting")


def test_a_supervisor_examines_only_where_assigned(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    eve = supervisor(app_factory, database, "eve", "Eve Examiner")
    sue = supervisor(app_factory, database, "sue", "Sue Supervisor")
    work_id = prepared_work(app_factory, database, "MASTERS_THESIS")
    assert assign(app_factory, work_id, "examiner", eve, 0).status_code == 201
    owner = Actor(app_factory(), "researcher")
    owner.move(work_id, "REQUEST_PROGRESS_REVIEW", 0)
    Actor(app_factory(), "coordinator").move(work_id, "APPROVE_PROGRESSION", 1)
    submitted(owner, database, submission_store, work_id, "SUBMIT_DISSERTATION", 2)
    relay_outbox(database, worker_outbox_handlers(), batch_size=200)

    outsider = Actor(app_factory(), "sue")
    assert outsider.client.get(f"{API}/research-works/{work_id}").status_code == 404
    assert outsider.move(work_id, "RECOMMEND_APPROVAL", 3).status_code == 404
    assert work_id not in view(outsider, "waiting")
    assert sue  # holds the Supervisor role, but no position on this work

    workflow = reviewed(Actor(app_factory(), "eve"), database, work_id, "RECOMMEND_APPROVAL", 3)
    assert workflow["current_stage"]["code"] == "FINAL_APPROVAL"


# --- Migration ------------------------------------------------------------------------


def _grant(
    connection: Any,
    user_id: UUID,
    role_id: UUID,
    department_id: str,
    *,
    revoked: bool = False,
) -> UUID:
    grant_id = uuid4()
    now = utc_now()
    connection.execute(
        text(
            "INSERT INTO user_roles (id, user_id, role_id, department_id, starts_at, created_at,"
            " revoked_at) VALUES (:id, :user_id, :role_id, :department_id, :starts_at, :now,"
            " :revoked_at)"
        ),
        {
            "id": grant_id,
            "user_id": user_id,
            "role_id": role_id,
            "department_id": UUID(department_id),
            "starts_at": now - timedelta(days=30),
            "now": now,
            "revoked_at": now - timedelta(days=1) if revoked else None,
        },
    )
    return grant_id


def _grant_of(connection: Any, grant_id: UUID) -> Any:
    return (
        connection.execute(
            text("SELECT role_id, revoked_at FROM user_roles WHERE id = :id"), {"id": grant_id}
        )
        .mappings()
        .one()
    )


def test_migration_moves_reviewer_grants_to_supervisor_and_reverses(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    migrations: Config,
) -> None:
    cs = cs_department(database)
    with database.connect() as connection:
        math = str(find_department_id(connection, science(database), "MATH"))
    sam = supervisor(app_factory, database, "sam", "Sam Supervisor")
    eve = supervisor(app_factory, database, "eve", "Eve Examiner")
    work_id = approved_work(app_factory, "MASTERS_THESIS")
    sam_browser = Actor(app_factory(), "sam")
    config = migrations

    command.downgrade(config, BEFORE)
    with database.begin() as connection:
        # Eve held only the old role and examines the work.
        [eve_grant] = connection.execute(
            text("SELECT id FROM user_roles WHERE user_id = :user"), {"user": eve}
        ).scalars()
        connection.execute(
            text("UPDATE user_roles SET role_id = :reviewer WHERE id = :id"),
            {"reviewer": REVIEWER, "id": eve_grant},
        )
        connection.execute(
            text(
                "INSERT INTO work_assignments (id, research_work_id, user_id, role, started_at,"
                " assigned_by) VALUES (:id, :work, :user, 'examiner', :now, :by)"
            ),
            {
                "id": uuid4(),
                "work": UUID(work_id),
                "user": eve,
                "now": utc_now(),
                "by": people["coordinator"],
            },
        )
        # Sam held both roles, and his session and remembered role were the old one.
        [sam_supervisor] = connection.execute(
            text("SELECT id FROM user_roles WHERE user_id = :user"), {"user": sam}
        ).scalars()
        sam_reviewer = _grant(connection, sam, REVIEWER, cs)
        history = _grant(connection, sam, REVIEWER, math, revoked=True)
        connection.execute(
            text("UPDATE auth_sessions SET active_role_assignment_id = :grant WHERE user_id = :u"),
            {"grant": sam_reviewer, "u": sam},
        )
        connection.execute(
            text("UPDATE users SET last_active_role_assignment_id = :grant WHERE id = :u"),
            {"grant": sam_reviewer, "u": sam},
        )

    command.upgrade(config, "head")

    with database.connect() as connection:
        assert (
            connection.execute(
                text("SELECT count(*) FROM roles WHERE code = 'reviewer'")
            ).scalar_one()
            == 0
        )
        converted = _grant_of(connection, eve_grant)
        assert (converted["role_id"], converted["revoked_at"]) == (SUPERVISOR, None)
        assert _grant_of(connection, sam_reviewer)["revoked_at"] is not None
        assert _grant_of(connection, history)["role_id"] == SUPERVISOR
        assert _grant_of(connection, history)["revoked_at"] is not None
        assert set(
            connection.execute(
                text("SELECT active_role_assignment_id FROM auth_sessions WHERE user_id = :u"),
                {"u": sam},
            ).scalars()
        ) == {sam_supervisor}
        assert (
            connection.execute(
                text("SELECT last_active_role_assignment_id FROM users WHERE id = :u"), {"u": sam}
            ).scalar_one()
            == sam_supervisor
        )
        audited = connection.execute(
            text(
                "SELECT details->>'outcome' FROM audit_records"
                " WHERE action = 'identity.role_migrated' ORDER BY 1"
            )
        ).scalars()
        assert list(audited) == ["converted", "converted", "deduplicated"]

    # Nobody was signed out, and the examiner still sees and holds the work.
    me = body(sam_browser.client.get(f"{API}/me"))
    assert me["active_role"]["role_code"] == "supervisor"
    examiner = Actor(app_factory(), "eve")
    assert [role["role_code"] for role in examiner.me["roles"]] == ["supervisor"]
    assert examiner.client.get(f"{API}/research-works/{work_id}").status_code == 200

    command.downgrade(config, BEFORE)
    with database.connect() as connection:
        assert (
            connection.execute(
                text("SELECT count(*) FROM roles WHERE code = 'reviewer'")
            ).scalar_one()
            == 1
        )
        assert _grant_of(connection, eve_grant)["role_id"] == REVIEWER
        restored = _grant_of(connection, sam_reviewer)
        assert (restored["role_id"], restored["revoked_at"]) == (REVIEWER, None)
        assert _grant_of(connection, history)["role_id"] == REVIEWER
        assert _grant_of(connection, history)["revoked_at"] is not None
    command.upgrade(config, "head")


def test_downgrade_refuses_states_the_old_rules_cannot_hold(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    migrations: Config,
) -> None:
    sam = supervisor(app_factory, database, "sam", "Sam Supervisor")
    work_id = approved_work(app_factory, "MASTERS_THESIS")
    config = migrations

    # An examiner who never held the Reviewer / Examiner role.
    assert assign(app_factory, work_id, "examiner", sam, 0).status_code == 201
    with pytest.raises(RuntimeError, match="never held the Reviewer / Examiner role"):
        command.downgrade(config, BEFORE)

    # One person in both positions.
    assert assign(app_factory, work_id, "supervisor", sam, 1).status_code == 201
    with pytest.raises(RuntimeError, match="both supervisor and examiner"):
        command.downgrade(config, BEFORE)
