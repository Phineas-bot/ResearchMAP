"""ResearchWork teams, assignments and role-aware counts (RM-025)."""

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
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

from app.documents_submissions.storage import SubmissionFileStore
from app.governance_audit.public import audit_trail
from app.identity.public import utc_now
from app.organization.public import create_faculty, find_department_id
from app.system.work import outbox_events

pytestmark = pytest.mark.postgres

REASON = "Moved to another faculty for the next term."


@dataclass(frozen=True)
class Cast:
    cs: str
    math: str
    sam: UUID  # Supervisor, Computer Science
    sue: UUID  # Supervisor, Computer Science
    eve: UUID  # Supervisor who examines, Computer Science
    cleo: UUID  # Researcher and Supervisor, Computer Science


@pytest.fixture
def cast(app_factory: AppFactory, database: Engine, people: dict[str, UUID]) -> Cast:
    faculty = science(database)
    with database.connect() as connection:
        cs = str(find_department_id(connection, faculty, "CS"))
        math = str(find_department_id(connection, faculty, "MATH"))
    return Cast(
        cs=cs,
        math=math,
        sam=person(
            app_factory, "sam", "Sam Supervisor", [{"role_code": "supervisor", "department_id": cs}]
        ),
        sue=person(
            app_factory, "sue", "Sue Supervisor", [{"role_code": "supervisor", "department_id": cs}]
        ),
        eve=person(
            app_factory, "eve", "Eve Examiner", [{"role_code": "supervisor", "department_id": cs}]
        ),
        cleo=person(
            app_factory,
            "cleo",
            "Cleo Colleague",
            [
                {"role_code": "researcher", "department_id": cs},
                {"role_code": "supervisor", "department_id": cs},
            ],
        ),
    )


def team(actor: Actor, work_id: str) -> dict[str, Any]:
    response = actor.client.get(f"{API}/research-works/{work_id}/team")
    assert response.status_code == 200, response.text
    return body(response)


def post(actor: Actor, path: str, payload: dict[str, Any], key: str | None = None) -> Any:
    return actor.client.post(
        f"{API}/research-works/{path}",
        json=payload,
        headers=csrf(actor.me) | {"Idempotency-Key": key or uuid4().hex},
    )


def assign(
    actor: Actor,
    work_id: str,
    role: str,
    user_id: UUID,
    revision: int,
    *,
    replaces: str | None = None,
    reason: str | None = None,
    key: str | None = None,
) -> Any:
    payload: dict[str, Any] = {"role": role, "user_id": str(user_id), "team_revision": revision}
    if replaces is not None:
        payload["replaces_id"] = replaces
    if reason is not None:
        payload["reason"] = reason
    return post(actor, f"{work_id}/assignments", payload, key)


def assigned(actor: Actor, work_id: str, role: str, user_id: UUID, revision: int) -> dict[str, Any]:
    response = assign(actor, work_id, role, user_id, revision)
    assert response.status_code == 201, response.text
    return body(response)


def rows(database: Engine, work_id: str) -> tuple[int, int, int, int, int]:
    """The work's participants, assignments, commands, audit records and events."""
    with database.connect() as connection:
        return tuple(  # type: ignore[return-value]
            connection.execute(text(statement), {"work": work_id}).scalar_one()
            for statement in (
                "SELECT count(*) FROM research_participants WHERE research_work_id = :work",
                "SELECT count(*) FROM work_assignments WHERE research_work_id = :work",
                "SELECT count(*) FROM team_commands WHERE research_work_id = :work",
                "SELECT count(*) FROM audit_records WHERE resource_id = :work",
                "SELECT count(*) FROM outbox_events WHERE aggregate_id = :work",
            )
        )


def to_supervisor_review(
    app_factory: AppFactory, database: Engine, store: SubmissionFileStore, work_id: str
) -> None:
    owner = Actor(app_factory(), "researcher")
    moved(owner, work_id, "START_DRAFT_SUBMISSION", 0)
    submitted(owner, database, store, work_id, "SUBMIT_DRAFT", 1)


def test_the_lead_researcher_is_recorded_and_system_managed(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], cast: Cast
) -> None:
    work_id = approved_work(app_factory)
    coordinator = Actor(app_factory(), "coordinator")

    [lead] = team(coordinator, work_id)["participants"]
    refused = post(
        coordinator,
        f"{work_id}/participants/{lead['id']}/end",
        {"reason": REASON, "team_revision": 0},
    )

    assert lead["contribution_role"] == "lead"
    assert lead["person"] == {"id": str(people["researcher"]), "display_name": "Rui Researcher"}
    assert lead["added_by"] is None
    assert lead["ended_at"] is None
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "lead_researcher_fixed"
    with pytest.raises(DBAPIError), database.begin() as connection:
        connection.execute(
            text(
                "UPDATE research_participants SET ended_at = now(), ended_by = user_id,"
                " end_reason = 'Removed by hand.' WHERE research_work_id = :work"
            ),
            {"work": work_id},
        )


def test_an_assigned_supervisor_sees_the_work_and_performs_its_stage(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    cast: Cast,
    submission_store: SubmissionFileStore,
) -> None:
    work_id = approved_work(app_factory)
    coordinator = Actor(app_factory(), "coordinator")
    supervisor = Actor(app_factory(), "sam")
    assert supervisor.workflow(work_id).status_code == 404

    change = assigned(coordinator, work_id, "supervisor", cast.sam, 0)
    to_supervisor_review(app_factory, database, submission_store, work_id)
    visible_workflow = supervisor.workflow(work_id)
    assert visible_workflow.status_code == 200, visible_workflow.text
    workflow = body(visible_workflow)

    assert change["team_revision"] == 1
    assert change["assignment"]["person"] == {"id": str(cast.sam), "display_name": "Sam Supervisor"}
    assert change["assignment"]["assigned_by"]["id"] == str(people["coordinator"])
    assert change["assignment"]["eligible"] is True
    assert change["replaced"] is None
    assert workflow["waiting_for"] == {"responsible": "supervisor", "awaiting_assignment": False}
    assert [action["code"] for action in workflow["actions"]] == [
        "REQUEST_SUPERVISOR_CORRECTIONS",
        "RECOMMEND_FINAL_SUBMISSION",
    ]
    assert body(Actor(app_factory(), "researcher").workflow(work_id))["actions"] == []
    result = reviewed(supervisor, database, work_id, "RECOMMEND_FINAL_SUBMISSION", 2)
    assert result["current_stage"]["code"] == "FINAL_SUBMISSION"
    assert result["history"][0]["actor_role"] == "supervisor"

    with database.connect() as connection:
        event = (
            connection.execute(
                select(outbox_events).where(
                    outbox_events.c.event_type == "research_lifecycle.supervisor_assigned"
                )
            )
            .mappings()
            .one()
        )
        started = next(
            record
            for record in audit_trail(connection, resource_id=UUID(work_id))
            if record.action == "research_work.assignment_started"
        )
    assert event["payload"]["user_id"] == str(cast.sam)
    assert event["payload"]["role"] == "supervisor"
    assert started.details["team_revision"] == 1
    assert started.details["role"] == "supervisor"


def test_assignment_rules_refuse_conflicts_and_ineligible_people(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], cast: Cast
) -> None:
    grant(app_factory, cast.sam, "researcher", department_id=cast.cs)
    work_id = approved_work(app_factory)
    coordinator = Actor(app_factory(), "coordinator")
    member = post(
        coordinator, f"{work_id}/participants", {"user_id": str(cast.cleo), "team_revision": 0}
    )
    assert member.status_code == 201, member.text
    assigned(coordinator, work_id, "supervisor", cast.sam, 1)
    before = rows(database, work_id)

    cases = [
        # The owner holds the Supervisor role, but owns the work.
        (
            assign(coordinator, work_id, "supervisor", people["researcher"], 2),
            409,
            "assignment_conflict",
        ),
        # Examiners need the Supervisor role in the department (RM-100).
        (
            assign(coordinator, work_id, "examiner", people["coordinator"], 2),
            422,
            "team_change_invalid",
        ),
        # A co-researcher is never assigned, even holding the Supervisor role.
        (assign(coordinator, work_id, "examiner", cast.cleo, 2), 409, "assignment_conflict"),
        # Nobody holds the same position twice.
        (assign(coordinator, work_id, "supervisor", cast.sam, 2), 409, "assignment_conflict"),
        # One active supervisor per work.
        (assign(coordinator, work_id, "supervisor", cast.sue, 2), 409, "assignment_role_filled"),
        # No role in the department.
        (
            assign(coordinator, work_id, "examiner", people["mathematician"], 2),
            422,
            "team_change_invalid",
        ),
        # A reason belongs only to a replacement.
        (
            assign(coordinator, work_id, "examiner", cast.eve, 2, reason=REASON),
            422,
            "team_change_invalid",
        ),
        # Assignees and the owner are never co-researchers.
        (
            post(
                coordinator,
                f"{work_id}/participants",
                {"user_id": str(cast.sam), "team_revision": 2},
            ),
            409,
            "participant_conflict",
        ),
        (
            post(
                coordinator,
                f"{work_id}/participants",
                {"user_id": str(people["researcher"]), "team_revision": 2},
            ),
            409,
            "participant_conflict",
        ),
        (
            post(
                coordinator,
                f"{work_id}/participants",
                {"user_id": str(cast.cleo), "team_revision": 2},
            ),
            409,
            "participant_conflict",
        ),
        # A stale team revision.
        (assign(coordinator, work_id, "examiner", cast.eve, 1), 409, "team_revision_changed"),
    ]

    for response, status, code in cases:
        assert response.status_code == status, response.text
        assert response.json()["error"]["code"] == code
    assert rows(database, work_id) == before
    co_researcher_as_supervisor = assign(
        coordinator,
        work_id,
        "supervisor",
        cast.cleo,
        2,
        replaces=team(coordinator, work_id)["assignments"][0]["id"],
        reason=REASON,
    )
    assert co_researcher_as_supervisor.status_code == 409
    assert co_researcher_as_supervisor.json()["error"]["message"] == (
        "A co-researcher on this work can't be its supervisor or examiner."
    )
    assert rows(database, work_id) == before


def test_only_the_departments_coordinator_changes_the_team(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], cast: Cast
) -> None:
    grant(
        app_factory, people["mathematician"], "faculty_administrator", faculty_id=science(database)
    )
    grant(app_factory, people["admin"], "department_coordinator", department_id=cast.math)
    work_id = approved_work(app_factory)
    coordinator = Actor(app_factory(), "coordinator")
    assigned(coordinator, work_id, "supervisor", cast.sam, 0)
    before = rows(database, work_id)

    refused = {
        "owner": (Actor(app_factory(), "researcher"), 403),
        "assigned supervisor": (Actor(app_factory(), "sam"), 403),
        "dean": (Actor(app_factory(), "mathematician").act_as("faculty_administrator"), 403),
        "other department's coordinator": (
            Actor(app_factory(), "admin").act_as("department_coordinator"),
            404,
        ),
        "system administrator": (Actor(app_factory(), "admin").act_as("system_administrator"), 404),
    }
    for label, (actor, status) in refused.items():
        for response in (
            assign(actor, work_id, "examiner", cast.eve, 1),
            post(actor, f"{work_id}/participants", {"user_id": str(cast.cleo), "team_revision": 1}),
            actor.client.get(f"{API}/research-works/{work_id}/candidates?for=examiner"),
        ):
            assert response.status_code == status, (label, response.text)
    assert team(Actor(app_factory(), "sam"), work_id)["can_manage"] is False
    assert team(coordinator, work_id)["can_manage"] is True
    assert rows(database, work_id) == before


def test_replacement_is_atomic_and_keeps_the_history(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], cast: Cast
) -> None:
    work_id = approved_work(app_factory)
    coordinator = Actor(app_factory(), "coordinator")
    first = assigned(coordinator, work_id, "supervisor", cast.sam, 0)["assignment"]
    before = rows(database, work_id)

    short = assign(
        coordinator, work_id, "supervisor", cast.sue, 1, replaces=first["id"], reason="Busy."
    )
    ineligible = assign(
        coordinator,
        work_id,
        "supervisor",
        people["coordinator"],
        1,
        replaces=first["id"],
        reason=REASON,
    )
    assert short.status_code == 422
    assert ineligible.status_code == 422
    assert rows(database, work_id) == before
    assert team(coordinator, work_id)["assignments"][0]["ended_at"] is None

    response = assign(
        coordinator,
        work_id,
        "supervisor",
        cast.sue,
        1,
        replaces=first["id"],
        reason=f"  {REASON}\r\n",
    )

    assert response.status_code == 201, response.text
    change = body(response)
    assert change["team_revision"] == 2
    assert change["replaced"]["id"] == first["id"]
    assert change["replaced"]["end_reason"] == REASON
    assert change["replaced"]["ended_by"]["id"] == str(people["coordinator"])
    assert change["assignment"]["replaces_id"] == first["id"]
    history = team(coordinator, work_id)["assignments"]
    assert [(item["person"]["display_name"], item["ended_at"] is None) for item in history] == [
        ("Sam Supervisor", False),
        ("Sue Supervisor", True),
    ]
    # Others see that it ended, not why.
    seen_by_owner = team(Actor(app_factory(), "researcher"), work_id)["assignments"]
    assert seen_by_owner[0]["end_reason"] is None
    assert seen_by_owner[0]["eligible"] is None
    assert Actor(app_factory(), "sam").workflow(work_id).status_code == 404
    with database.connect() as connection:
        events = connection.execute(
            select(outbox_events.c.event_type, outbox_events.c.payload).where(
                outbox_events.c.aggregate_id == UUID(work_id),
                outbox_events.c.event_type.like("research_lifecycle.%assign%"),
            )
        ).all()
    assert sorted(kind for kind, _ in events) == [
        "research_lifecycle.assignment_ended",
        "research_lifecycle.supervisor_assigned",
        "research_lifecycle.supervisor_assigned",
    ]
    assert REASON not in str([payload for _, payload in events])

    # Replacing an assignment that is no longer active changes nothing.
    stale = assign(
        coordinator, work_id, "supervisor", cast.sam, 2, replaces=first["id"], reason=REASON
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "assignment_not_active"


def test_concurrent_replacements_record_exactly_one(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], cast: Cast
) -> None:
    work_id = approved_work(app_factory)
    first = assigned(Actor(app_factory(), "coordinator"), work_id, "supervisor", cast.sam, 0)
    coordinators = [Actor(app_factory(), "coordinator") for _ in range(2)]

    def replace(pair: tuple[Actor, UUID]) -> int:
        actor, user_id = pair
        return assign(
            actor,
            work_id,
            "supervisor",
            user_id,
            1,
            replaces=first["assignment"]["id"],
            reason=REASON,
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(replace, zip(coordinators, (cast.sue, cast.cleo), strict=True)))

    assert statuses == [201, 409]
    active = [
        item for item in team(coordinators[0], work_id)["assignments"] if item["ended_at"] is None
    ]
    assert len(active) == 1


def test_team_commands_are_idempotent(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], cast: Cast
) -> None:
    work_id = approved_work(app_factory)
    coordinator = Actor(app_factory(), "coordinator")
    key = uuid4().hex

    first = assign(coordinator, work_id, "supervisor", cast.sam, 0, key=key)
    retry = assign(coordinator, work_id, "supervisor", cast.sam, 0, key=key)
    after = rows(database, work_id)
    reused = [
        assign(coordinator, work_id, "supervisor", cast.sue, 0, key=key),
        assign(coordinator, work_id, "examiner", cast.eve, 1, key=key),
        post(
            coordinator,
            f"{work_id}/participants",
            {"user_id": str(cast.cleo), "team_revision": 1},
            key,
        ),
    ]

    assert first.status_code == 201
    assert retry.status_code == 200
    assert body(retry) == body(first)
    for response in reused:
        assert response.status_code == 409, response.text
        assert response.json()["error"]["code"] == "idempotency_key_reused"
    assert rows(database, work_id) == after

    member_key = uuid4().hex
    added = post(
        coordinator,
        f"{work_id}/participants",
        {"user_id": str(cast.cleo), "team_revision": 1},
        member_key,
    )
    again = post(
        coordinator,
        f"{work_id}/participants",
        {"user_id": str(cast.cleo), "team_revision": 1},
        member_key,
    )
    assert (added.status_code, again.status_code) == (201, 200)
    assert body(again) == body(added)


def test_ending_an_assignment_needs_a_reason_and_ends_access(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], cast: Cast
) -> None:
    work_id = approved_work(app_factory)
    coordinator = Actor(app_factory(), "coordinator")
    assignment = assigned(coordinator, work_id, "examiner", cast.eve, 0)["assignment"]
    examiner = Actor(app_factory(), "eve")
    assert examiner.workflow(work_id).status_code == 200

    missing = post(
        coordinator, f"{work_id}/assignments/{assignment['id']}/end", {"team_revision": 1}
    )
    ended = post(
        coordinator,
        f"{work_id}/assignments/{assignment['id']}/end",
        {"reason": REASON, "team_revision": 1},
    )
    again = post(
        coordinator,
        f"{work_id}/assignments/{assignment['id']}/end",
        {"reason": REASON, "team_revision": 2},
    )

    assert missing.status_code == 422
    assert missing.json()["error"]["details"]["field_errors"] == [
        {"field": "reason", "message": "Give a reason of at least 10 characters."}
    ]
    assert ended.status_code == 200, ended.text
    assert body(ended)["assignment"]["end_reason"] == REASON
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "assignment_not_active"
    assert examiner.workflow(work_id).status_code == 404
    assert team(coordinator, work_id)["assignments"][0]["ended_at"] is not None


def test_a_revoked_role_ends_authority_and_marks_the_assignment_ineligible(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    cast: Cast,
    submission_store: SubmissionFileStore,
) -> None:
    work_id = approved_work(app_factory)
    coordinator = Actor(app_factory(), "coordinator")
    assigned(coordinator, work_id, "supervisor", cast.sam, 0)
    to_supervisor_review(app_factory, database, submission_store, work_id)
    supervisor = Actor(app_factory(), "sam")
    assert body(supervisor.workflow(work_id))["actions"]

    admin = Actor(app_factory(), "admin")
    listed_users: list[dict[str, Any]] = body(admin.client.get(f"{API}/admin/users?page_size=100"))[
        "items"
    ]
    grant_id = next(
        role["assignment_id"]
        for user in listed_users
        if user["id"] == str(cast.sam)
        for role in user["roles"]
        if role["role_code"] == "supervisor"
    )
    revoked = admin.client.delete(
        f"{API}/admin/users/{cast.sam}/role-assignments/{grant_id}", headers=csrf(admin.me)
    )
    assert revoked.status_code == 204, revoked.text

    assert supervisor.workflow(work_id).status_code in {401, 403, 404}
    assert Actor(app_factory(), "sue").workflow(work_id).status_code == 404
    [held] = team(coordinator, work_id)["assignments"]
    assert held["ended_at"] is None
    assert held["eligible"] is False
    workflow = body(coordinator.workflow(work_id))
    assert workflow["waiting_for"] == {"responsible": "supervisor", "awaiting_assignment": True}
    unassigned = coordinator.client.get(f"{API}/research-works?view=unassigned").json()
    assert [item["id"] for item in unassigned["items"]] == [work_id]
    assert unassigned["items"][0]["supervisor"]["eligible"] is False
    replaced = assign(
        coordinator, work_id, "supervisor", cast.sue, 1, replaces=held["id"], reason=REASON
    )
    assert replaced.status_code == 201, replaced.text
    assert body(Actor(app_factory(), "sue").workflow(work_id))["actions"]


def test_co_researchers_view_the_work_but_have_no_workflow_authority(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], cast: Cast
) -> None:
    work_id = approved_work(app_factory)
    coordinator = Actor(app_factory(), "coordinator")
    added = body(
        post(
            coordinator, f"{work_id}/participants", {"user_id": str(cast.cleo), "team_revision": 0}
        )
    )
    colleague = Actor(app_factory(), "cleo")

    workflow = body(colleague.workflow(work_id))
    detail = body(colleague.client.get(f"{API}/research-works/{work_id}"))
    mine = colleague.client.get(f"{API}/research-works?view=mine").json()

    assert added["participant"]["contribution_role"] == "co_researcher"
    assert detail["audience"] == "co_researcher"
    assert workflow["actions"] == []
    assert colleague.move(work_id, "START_DRAFT_SUBMISSION", 0).status_code == 403
    assert [item["id"] for item in mine["items"]] == [work_id]
    assert colleague.client.get(f"{API}/research-works?view=waiting").json()["total"] == 0

    ended = post(
        coordinator,
        f"{work_id}/participants/{added['participant']['id']}/end",
        {"reason": REASON, "team_revision": 1},
    )
    assert ended.status_code == 200, ended.text
    assert colleague.workflow(work_id).status_code == 404
    rejoined = post(
        coordinator, f"{work_id}/participants", {"user_id": str(cast.cleo), "team_revision": 2}
    )
    assert rejoined.status_code == 201
    history = [
        item
        for item in team(coordinator, work_id)["participants"]
        if item["person"]["id"] == str(cast.cleo)
    ]
    assert [item["ended_at"] is None for item in history] == [False, True]


def test_team_history_is_enforced_by_the_database(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], cast: Cast
) -> None:
    work_id = approved_work(app_factory)
    coordinator = Actor(app_factory(), "coordinator")
    assigned(coordinator, work_id, "supervisor", cast.sam, 0)
    post(coordinator, f"{work_id}/participants", {"user_id": str(cast.cleo), "team_revision": 1})

    for statement, error in (
        ("DELETE FROM work_assignments WHERE research_work_id = :work", DBAPIError),
        ("UPDATE work_assignments SET user_id = :other WHERE research_work_id = :work", DBAPIError),
        ("DELETE FROM research_participants WHERE research_work_id = :work", DBAPIError),
        ("UPDATE team_commands SET command = 'assign' WHERE research_work_id = :work", DBAPIError),
        ("DELETE FROM team_commands WHERE research_work_id = :work", DBAPIError),
        (
            "INSERT INTO research_participants"
            " (id, research_work_id, user_id, contribution_role, started_at, added_by)"
            " VALUES (gen_random_uuid(), :work, :other, 'co_researcher', now(), :other)",
            IntegrityError,
        ),
        (
            "INSERT INTO work_assignments"
            " (id, research_work_id, user_id, role, started_at, assigned_by)"
            " VALUES (gen_random_uuid(), :work, :third, 'supervisor', now(), :third)",
            IntegrityError,
        ),
    ):
        with pytest.raises(error), database.begin() as connection:
            connection.execute(
                text(statement), {"work": work_id, "other": cast.cleo, "third": cast.sue}
            )
    with database.begin() as connection:
        connection.execute(
            text(
                "UPDATE work_assignments SET ended_at = now(), ended_by = assigned_by,"
                " end_reason = 'Ended directly for this test.' WHERE research_work_id = :work"
            ),
            {"work": work_id},
        )
    with pytest.raises(DBAPIError), database.begin() as connection:
        connection.execute(
            text(
                "UPDATE work_assignments SET end_reason = 'Changed afterwards, twice.'"
                " WHERE research_work_id = :work"
            ),
            {"work": work_id},
        )


def summary(actor: Actor) -> dict[str, int]:
    views = actor.client.get(f"{API}/research-works/summary").json()["views"]
    return {view["key"]: view["count"] for view in views}


def listed(actor: Actor, view: str) -> tuple[int, set[str]]:
    response = actor.client.get(f"{API}/research-works?view={view}&page_size=100")
    assert response.status_code == 200, response.text
    page = body(response)
    return page["total"], {item["id"] for item in page["items"]}


def test_counts_reconcile_with_lists_and_respect_boundaries(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    cast: Cast,
    submission_store: SubmissionFileStore,
) -> None:
    faculty = science(database)
    grant(app_factory, people["coordinator"], "department_coordinator", department_id=cast.math)
    grant(app_factory, people["coordinator"], "research_administrator")
    grant(app_factory, people["mathematician"], "faculty_administrator", faculty_id=faculty)
    with database.begin() as connection:
        engineering = create_faculty(connection, code="ENG", name="Engineering", now=utc_now())
    grant(app_factory, people["admin"], "faculty_administrator", faculty_id=engineering.id)

    thesis = approved_work(app_factory, "MASTERS_THESIS")  # waits for the coordinator soon
    bsc = approved_work(app_factory)  # gets a supervisor, then waits for them
    faculty_work = approved_work(app_factory, "FACULTY_RESEARCH")  # completed, ready to archive
    math_work = approved_work(
        app_factory, "FACULTY_RESEARCH", owner="mathematician", department="MATH"
    )

    owner = Actor(app_factory(), "researcher")
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")
    moved(owner, thesis, "REQUEST_PROGRESS_REVIEW", 0)
    assigned(coordinator, bsc, "supervisor", cast.sam, 0)
    to_supervisor_review(app_factory, database, submission_store, bsc)
    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")
    moved(owner, faculty_work, "START_OUTPUT_SUBMISSION", 0)
    submitted(owner, database, submission_store, faculty_work, "SUBMIT_OUTPUT", 1)
    reviewed(dean, database, faculty_work, "APPROVE", 2)

    expected: dict[str, tuple[Actor, dict[str, set[str]]]] = {
        "researcher": (
            owner,
            {"mine": {thesis, bsc, faculty_work}, "waiting": set()},
        ),
        "supervisor": (Actor(app_factory(), "sam"), {"assigned": {bsc}, "waiting": {bsc}}),
        "unassigned supervisor": (
            Actor(app_factory(), "sue"),
            {"assigned": set(), "waiting": set()},
        ),
        "coordinator": (
            coordinator,
            {
                "department": {thesis, bsc, faculty_work},
                "waiting": {thesis},
                # The thesis needs an examiner; the BSc project has its supervisor.
                "unassigned": {thesis},
            },
        ),
        "Mathematics coordinator": (
            Actor(app_factory(), "coordinator").act_as("department_coordinator", "MATH"),
            {"department": {math_work}, "waiting": set(), "unassigned": set()},
        ),
        "dean": (dean, {"faculty": {thesis, bsc, faculty_work, math_work}, "waiting": set()}),
        "other faculty's dean": (
            Actor(app_factory(), "admin").act_as("faculty_administrator"),
            {"faculty": set(), "waiting": set()},
        ),
        "research administrator": (
            Actor(app_factory(), "coordinator").act_as("research_administrator"),
            {"ready_to_archive": {faculty_work}, "archival": {faculty_work}},
        ),
    }
    for label, (actor, views) in expected.items():
        counts = summary(actor)
        assert set(counts) == set(views), label
        for key, works in views.items():
            total, ids = listed(actor, key)
            assert counts[key] == total == len(ids), (label, key)
            assert ids == works, (label, key)
            # "Waiting for you" is exactly where the viewer has an action now.
            for work_id in ids:
                if key in {"waiting", "ready_to_archive"}:
                    assert body(actor.workflow(work_id))["actions"], (label, work_id)

    system = Actor(app_factory(), "admin").act_as("system_administrator")
    assert summary(system) == {}
    unavailable = system.client.get(f"{API}/research-works?view=department")
    assert unavailable.status_code == 422
    assert unavailable.json()["error"]["code"] == "view_unavailable"


def test_candidates_are_coordinator_only_searchable_and_minimal(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], cast: Cast
) -> None:
    work_id = approved_work(app_factory)
    coordinator = Actor(app_factory(), "coordinator")
    assigned(coordinator, work_id, "supervisor", cast.sam, 0)
    url = f"{API}/research-works/{work_id}/candidates"

    supervisors = body(coordinator.client.get(f"{url}?for=supervisor"))
    searched = body(coordinator.client.get(f"{url}?for=supervisor&q=sue"))
    paged = body(coordinator.client.get(f"{url}?for=supervisor&page_size=1&page=2"))
    researchers = body(coordinator.client.get(f"{url}?for=co_researcher"))
    examiners = body(coordinator.client.get(f"{url}?for=examiner"))

    # The owner and the current supervisor are left out.
    assert [item["display_name"] for item in supervisors["items"]] == [
        "Cleo Colleague",
        "Eve Examiner",
        "Sue Supervisor",
    ]
    # The supervisor may also be the examiner (RM-100).
    assert [item["display_name"] for item in examiners["items"]] == [
        "Cleo Colleague",
        "Eve Examiner",
        "Sam Supervisor",
        "Sue Supervisor",
    ]
    assert set(supervisors["items"][0]) == {"id", "display_name"}
    assert [item["display_name"] for item in searched["items"]] == ["Sue Supervisor"]
    assert (paged["total"], [item["display_name"] for item in paged["items"]]) == (
        3,
        ["Eve Examiner"],
    )
    assert [item["display_name"] for item in researchers["items"]] == ["Cleo Colleague"]
    assert coordinator.client.get(f"{url}?for=supervisor&q=%25").json()["total"] == 0


def alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", os.environ["TEST_DATABASE_URL"].replace("%", "%%"))
    return config


def test_migration_backfills_lead_researchers_and_protects_team_history(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], cast: Cast
) -> None:
    works = [approved_work(app_factory), approved_work(app_factory, "MASTERS_THESIS")]
    config = alembic_config()

    command.downgrade(config, "20260929_0008")
    command.upgrade(config, "head")

    coordinator = Actor(app_factory(), "coordinator")
    for work_id in works:
        [lead] = team(coordinator, work_id)["participants"]
        assert lead["contribution_role"] == "lead"
        assert lead["person"]["id"] == str(people["researcher"])
    assigned(coordinator, works[0], "supervisor", cast.sam, 0)
    with pytest.raises(RuntimeError, match="team records would be lost"):
        command.downgrade(config, "20260929_0008")
    assert team(coordinator, works[0])["team_revision"] == 1


def test_hidden_work_is_not_found_for_team_reads(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    cast: Cast,
    client: TestClient,
) -> None:
    work_id = approved_work(app_factory)
    for actor in (
        Actor(app_factory(), "mathematician"),
        Actor(app_factory(), "admin"),
        Actor(app_factory(), "sam"),
    ):
        for path in ("team", "participants", "assignments"):
            response = actor.client.get(f"{API}/research-works/{work_id}/{path}")
            assert response.status_code == 404, (actor.name, path)
            assert error_without_request_id(response)["code"] == "not_found"
    assert client.get(f"{API}/research-works/{work_id}/team").status_code == 401
    assert client.get(f"{API}/research-works/summary").status_code == 401
