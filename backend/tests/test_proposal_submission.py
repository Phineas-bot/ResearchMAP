from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID

import pytest
from api_support import (
    API,
    body,
    csrf,
    current_semester,
    error_without_request_id,
    role_assignment,
    sign_in,
)
from conftest import AppFactory
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import IntegrityError

from app.governance_audit.public import audit_trail
from app.system.work import outbox_events

pytestmark = pytest.mark.postgres

COMPLETE: dict[str, Any] = {
    "research_type": "MASTERS_THESIS",
    "title": "Low-cost sensor networks for campus energy demand",
    "abstract": "Campus buildings use most of the university's energy.",
    "keywords": ["energy demand", "sensor networks"],
    "methodology_summary": "Six-week deployment of 40 sensor nodes.",
}
SUBMITTED_EVENT = "research_lifecycle.proposal_submitted"


def create(client: TestClient, me: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    response = client.post(
        f"{API}/proposals",
        json=COMPLETE | {"semester_id": current_semester(client)} | overrides,
        headers=csrf(me),
    )
    assert response.status_code == 201, response.text
    return body(response)


def revise(client: TestClient, me: dict[str, Any], proposal: dict[str, Any], **changes: Any) -> Any:
    current = proposal["current_revision"]
    payload = {
        "base_version_number": proposal["current_version_number"],
        "title": current["title"],
        "abstract": current["abstract"],
        "keywords": current["keywords"],
        "methodology_summary": current["methodology_summary"],
    } | changes
    return client.post(f"{API}/proposals/{proposal['id']}/versions", json=payload, headers=csrf(me))


def submit(
    client: TestClient, me: dict[str, Any], proposal: dict[str, Any], base: int | None = None
) -> Any:
    number = proposal["current_version_number"] if base is None else base
    return client.post(
        f"{API}/proposals/{proposal['id']}/submit",
        json={"base_version_number": number},
        headers=csrf(me),
    )


def events(database: Engine, proposal_id: str) -> list[Any]:
    with database.connect() as connection:
        return list(
            connection.execute(
                select(outbox_events).where(outbox_events.c.aggregate_id == UUID(proposal_id))
            ).mappings()
        )


def actions(database: Engine, proposal_id: str) -> list[str]:
    with database.connect() as connection:
        return [record.action for record in audit_trail(connection, resource_id=UUID(proposal_id))]


def status_in_database(database: Engine, proposal_id: str) -> str:
    with database.connect() as connection:
        return connection.execute(
            text("SELECT status FROM research_proposals WHERE id = :id"), {"id": proposal_id}
        ).scalar_one()


def test_the_owner_submits_and_the_department_coordinator_sees_it(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    owner, coordinator = app_factory(), app_factory()
    owner_me = sign_in(owner, "researcher")
    proposal = create(owner, owner_me)

    response = submit(owner, owner_me, proposal)

    assert response.status_code == 200, response.text
    submitted = body(response)
    assert submitted["status"] == "submitted"
    assert submitted["submitted_at"] is not None
    assert submitted["submitted_version_number"] == 1
    assert actions(database, proposal["id"]) == ["proposal.created", "proposal.submitted"]
    with database.connect() as connection:
        record = audit_trail(connection, resource_id=UUID(proposal["id"]))[-1]
    assert record.actor_user_id == people["researcher"]
    assert record.actor_role == "researcher"
    assert record.details["version_number"] == 1
    [event] = events(database, proposal["id"])
    assert event["event_type"] == SUBMITTED_EVENT
    assert event["event_version"] == 1
    assert event["aggregate_type"] == "research_proposal"
    assert event["actor"] == f"user:{people['researcher']}"
    assert event["payload"] == {
        "proposal_id": proposal["id"],
        "version_id": proposal["current_revision"]["id"],
        "version_number": 1,
        "department_id": proposal["department"]["id"],
        "research_type": "MASTERS_THESIS",
        "owner_user_id": str(people["researcher"]),
        "submitted_at": event["payload"]["submitted_at"],
    }
    assert COMPLETE["title"] not in str(event["payload"])

    sign_in(coordinator, "coordinator")
    queue = body(coordinator.get(f"{API}/proposals"))
    assert queue["total"] == 1
    [item] = queue["items"]
    assert item["id"] == proposal["id"]
    assert item["status"] == "submitted"
    assert item["owner"] == {"id": str(people["researcher"]), "display_name": "Rui Researcher"}
    detail = body(coordinator.get(f"{API}/proposals/{proposal['id']}"))
    assert detail["current_revision"]["abstract"] == COMPLETE["abstract"]
    assert [revision["version_number"] for revision in detail["revisions"]] == [1]


def test_a_proposal_can_be_submitted_only_once(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    proposal = create(client, me)
    assert submit(client, me, proposal).status_code == 200

    again = submit(client, me, proposal)

    assert again.status_code == 409
    assert again.json()["error"]["code"] == "proposal_already_submitted"
    assert actions(database, proposal["id"]) == ["proposal.created", "proposal.submitted"]
    assert len(events(database, proposal["id"])) == 1


def test_a_stale_submission_changes_nothing(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    proposal = create(client, me)
    assert revise(client, me, proposal, title="A newer title").status_code == 201

    response = submit(client, me, proposal, base=1)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "stale_revision"
    assert status_in_database(database, proposal["id"]) == "draft"
    assert "proposal.submitted" not in actions(database, proposal["id"])
    assert events(database, proposal["id"]) == []


def test_an_incomplete_draft_cannot_be_submitted(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    proposal = create(client, me, abstract="   ", keywords=[], methodology_summary="")

    response = submit(client, me, proposal)

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "proposal_incomplete"
    assert [item["field"] for item in error["details"]["field_errors"]] == [
        "abstract",
        "keywords",
        "methodology_summary",
    ]
    assert status_in_database(database, proposal["id"]) == "draft"
    assert actions(database, proposal["id"]) == ["proposal.created"]
    assert events(database, proposal["id"]) == []


def test_submission_needs_an_active_department(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    proposal = create(client, me)
    with database.begin() as connection:
        connection.execute(
            text("UPDATE departments SET status = 'inactive' WHERE id = :id"),
            {"id": proposal["department"]["id"]},
        )

    response = submit(client, me, proposal)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "department_unavailable"
    assert status_in_database(database, proposal["id"]) == "draft"
    assert events(database, proposal["id"]) == []


def test_submission_freezes_the_submitted_revision(
    client: TestClient, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    proposal = create(client, me)
    submitted = body(submit(client, me, proposal))

    edit = revise(client, me, submitted, title="Changed after submission")
    withdraw = client.post(f"{API}/proposals/{proposal['id']}/withdraw", headers=csrf(me))

    assert edit.status_code == 409
    assert edit.json()["error"]["code"] == "proposal_not_editable"
    assert withdraw.status_code in {404, 405}
    current = body(client.get(f"{API}/proposals/{proposal['id']}"))
    assert current["status"] == "submitted"
    assert current["current_version_number"] == 1
    listed = body(client.get(f"{API}/proposals"))["items"][0]
    assert listed["status"] == "submitted"
    assert listed["submitted_at"] == current["submitted_at"]


@pytest.mark.parametrize("intruder", ["mathematician", "coordinator", "admin"])
def test_only_the_owner_can_submit(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], intruder: str
) -> None:
    owner, other = app_factory(), app_factory()
    proposal = create(owner, sign_in(owner, "researcher"))
    other_me = sign_in(other, intruder)

    response = submit(other, other_me, proposal)

    # Researchers elsewhere cannot tell the proposal exists; other roles cannot submit at all.
    assert response.status_code == (404 if intruder == "mathematician" else 403)
    assert status_in_database(database, proposal["id"]) == "draft"


def test_the_owner_must_submit_in_the_drafting_role_with_a_csrf_token(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    proposal = create(client, me)
    without_csrf = client.post(
        f"{API}/proposals/{proposal['id']}/submit", json={"base_version_number": 1}
    )
    supervisor = role_assignment(me, "supervisor")
    client.put(f"{API}/me/active-role", json={"assignment_id": supervisor}, headers=csrf(me))

    as_supervisor = submit(client, me, proposal)

    assert without_csrf.status_code == 403
    assert without_csrf.json()["error"]["code"] == "csrf_failed"
    assert as_supervisor.status_code == 403
    assert status_in_database(database, proposal["id"]) == "draft"


def test_coordinators_see_only_submitted_proposals_of_their_department(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    owner, coordinator = app_factory(), app_factory()
    owner_me = sign_in(owner, "researcher")
    draft = create(owner, owner_me, title="A private draft")
    submitted = create(owner, owner_me)
    submit(owner, owner_me, submitted)
    sign_in(coordinator, "coordinator")
    missing = coordinator.get(f"{API}/proposals/00000000-0000-0000-0000-000000000000")

    queue = body(coordinator.get(f"{API}/proposals"))
    draft_detail = coordinator.get(f"{API}/proposals/{draft['id']}")
    draft_revision = coordinator.get(f"{API}/proposal-versions/{draft['current_revision']['id']}")

    assert [item["id"] for item in queue["items"]] == [submitted["id"]]
    assert queue["total"] == 1
    for response in (draft_detail, draft_revision):
        assert response.status_code == 404
        assert error_without_request_id(response) == error_without_request_id(missing)
        assert "private draft" not in response.text


def test_a_coordinator_of_another_department_sees_nothing(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    owner, admin, other = app_factory(), app_factory(), app_factory()
    owner_me = sign_in(owner, "researcher")
    proposal = create(owner, owner_me)
    submit(owner, owner_me, proposal)
    admin_me = sign_in(admin, "admin")
    other_me = sign_in(other, "mathematician")
    department = other_me["active_role"]["scope"]["department"]["id"]
    granted = admin.post(
        f"{API}/admin/users/{people['mathematician']}/role-assignments",
        json={"role_code": "department_coordinator", "department_id": department},
        headers=csrf(admin_me),
    )
    assert granted.status_code in {200, 201}, granted.text
    other_me = sign_in(other, "mathematician")
    other.put(
        f"{API}/me/active-role",
        json={"assignment_id": role_assignment(other_me, "department_coordinator")},
        headers=csrf(other_me),
    )

    queue = body(other.get(f"{API}/proposals"))
    detail = other.get(f"{API}/proposals/{proposal['id']}")

    assert queue == {"items": [], "page": 1, "page_size": 20, "total": 0}
    assert detail.status_code == 404


def test_coordinators_see_only_the_submitted_revision(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    owner, coordinator = app_factory(), app_factory()
    owner_me = sign_in(owner, "researcher")
    first = create(owner, owner_me)
    second = body(revise(owner, owner_me, first, abstract="A clearer abstract."))
    submit(owner, owner_me, second)
    sign_in(coordinator, "coordinator")

    detail = body(coordinator.get(f"{API}/proposals/{first['id']}"))
    earlier = coordinator.get(f"{API}/proposal-versions/{first['current_revision']['id']}")
    submitted = coordinator.get(f"{API}/proposal-versions/{second['current_revision']['id']}")

    assert [revision["version_number"] for revision in detail["revisions"]] == [2]
    assert detail["current_revision"]["abstract"] == "A clearer abstract."
    assert earlier.status_code == 404
    assert submitted.status_code == 200
    owner_view = body(owner.get(f"{API}/proposals/{first['id']}"))
    assert [revision["version_number"] for revision in owner_view["revisions"]] == [1, 2]


def test_the_queue_lists_the_oldest_submission_first(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    owner, coordinator = app_factory(), app_factory()
    owner_me = sign_in(owner, "researcher")
    older = create(owner, owner_me, title="Submitted first")
    newer = create(owner, owner_me, title="Submitted second")
    submit(owner, owner_me, older)
    submit(owner, owner_me, newer)
    sign_in(coordinator, "coordinator")

    queue = body(coordinator.get(f"{API}/proposals"))

    assert [item["title"] for item in queue["items"]] == ["Submitted first", "Submitted second"]


def test_viewing_the_queue_never_changes_the_proposal(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    owner, coordinator = app_factory(), app_factory()
    owner_me = sign_in(owner, "researcher")
    proposal = create(owner, owner_me)
    submitted = body(submit(owner, owner_me, proposal))
    sign_in(coordinator, "coordinator")

    coordinator.get(f"{API}/proposals")
    coordinator.get(f"{API}/proposals/{proposal['id']}")
    coordinator.get(f"{API}/proposal-versions/{proposal['current_revision']['id']}")

    after = body(owner.get(f"{API}/proposals/{proposal['id']}"))
    assert after["status"] == "submitted"
    assert after["updated_at"] == submitted["updated_at"]
    assert actions(database, proposal["id"]) == ["proposal.created", "proposal.submitted"]


def test_roles_without_a_proposal_workspace_are_refused(
    client: TestClient, people: dict[str, UUID]
) -> None:
    sign_in(client, "admin")

    response = client.get(f"{API}/proposals")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_the_database_rejects_an_inconsistent_submission_state(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    proposal = create(client, sign_in(client, "researcher"))

    with pytest.raises(IntegrityError), database.begin() as connection:
        connection.execute(
            text("UPDATE research_proposals SET status = 'submitted' WHERE id = :id"),
            {"id": proposal["id"]},
        )
    with pytest.raises(IntegrityError), database.begin() as connection:
        connection.execute(
            text("UPDATE research_proposals SET submitted_at = now() WHERE id = :id"),
            {"id": proposal["id"]},
        )


def test_concurrent_submissions_have_exactly_one_winner(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    first, second = app_factory(), app_factory()
    first_me = sign_in(first, "researcher")
    second_me = sign_in(second, "researcher")
    proposal = create(first, first_me)

    def attempt(session: tuple[TestClient, dict[str, Any]]) -> int:
        client, me = session
        return submit(client, me, proposal).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [(first, first_me), (second, second_me)]))

    assert sorted(results) == [200, 409]
    assert actions(database, proposal["id"]).count("proposal.submitted") == 1
    with database.connect() as connection:
        count = connection.execute(
            select(func.count())
            .select_from(outbox_events)
            .where(outbox_events.c.aggregate_id == UUID(proposal["id"]))
        ).scalar_one()
    assert count == 1
