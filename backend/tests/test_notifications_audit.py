from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, body, csrf, current_semester, sign_in
from conftest import AppFactory
from fastapi.testclient import TestClient
from research_support import Actor, approved_work, department_of, person, science
from sqlalchemy import Engine, select, update

from app.governance_audit.public import record_audit
from app.identity.tables import roles, user_roles
from app.system.work import outbox_events, relay_outbox
from app.worker import worker_outbox_handlers

pytestmark = pytest.mark.postgres


def _submit_proposal(client: TestClient) -> dict[str, object]:
    me = sign_in(client, "researcher")
    created = client.post(
        f"{API}/proposals",
        json={
            "research_type": "BSC_PROJECT",
            "semester_id": current_semester(client),
            "title": "Safe campus transport notifications",
            "abstract": "A study of accessible transport alerts on campus.",
            "keywords": ["accessibility", "transport"],
            "methodology_summary": "Structured interviews followed by a usability study.",
        },
        headers=csrf(me),
    )
    assert created.status_code == 201, created.text
    proposal = body(created)
    submitted = client.post(
        f"{API}/proposals/{proposal['id']}/submit",
        json={"base_version_number": 1},
        headers=csrf(me),
    )
    assert submitted.status_code == 200, submitted.text
    return proposal


def test_notification_delivery_is_scoped_deduplicated_and_reauthorized(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    proposal = _submit_proposal(app_factory())
    assert relay_outbox(database, worker_outbox_handlers(), batch_size=200) > 0

    coordinator = app_factory()
    sign_in(coordinator, "coordinator")
    page = coordinator.get(f"{API}/notifications")
    assert page.status_code == 200, page.text
    assert body(page)["unread_count"] == 1
    assert body(page)["items"] == [
        {
            "id": body(page)["items"][0]["id"],
            "type": "proposal_submitted",
            "title": "Proposal ready for review",
            "summary": "A submitted proposal in your department is ready for review.",
            "action_url": f"/review-queue/{proposal['id']}",
            "created_at": body(page)["items"][0]["created_at"],
            "read_at": None,
        }
    ]

    outsider = app_factory()
    sign_in(outsider, "mathematician")
    hidden = outsider.get(f"{API}/notifications")
    assert hidden.status_code == 200, hidden.text
    assert body(hidden)["items"] == []

    # Simulate an outbox replay. The recipient/event/type uniqueness key keeps one row.
    with database.begin() as connection:
        connection.execute(
            update(outbox_events)
            .where(outbox_events.c.event_type == "research_lifecycle.proposal_submitted")
            .values(published_at=None)
        )
    assert relay_outbox(database, worker_outbox_handlers(), batch_size=200) > 0
    replayed = coordinator.get(f"{API}/notifications")
    assert replayed.status_code == 200, replayed.text
    assert len(body(replayed)["items"]) == 1

    # Revoking the active governance grant removes the notification and the target route.
    with database.begin() as connection:
        coordinator_role = connection.execute(
            select(user_roles.c.id)
            .join(roles, roles.c.id == user_roles.c.role_id)
            .where(roles.c.code == "department_coordinator")
        ).scalar_one()
        connection.execute(
            update(user_roles)
            .where(user_roles.c.id == coordinator_role)
            .values(revoked_at=datetime(2026, 10, 2, 12, tzinfo=UTC))
        )
    after_revoke = coordinator.get(f"{API}/notifications")
    assert after_revoke.status_code == 200, after_revoke.text
    assert body(after_revoke)["items"] == []
    target = coordinator.get(f"{API}/review-queue/{proposal['id']}")
    assert target.status_code in {403, 404}


def test_notification_read_state_and_institutional_channel_policy(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    _submit_proposal(app_factory())
    relay_outbox(database, worker_outbox_handlers(), batch_size=200)
    coordinator = app_factory()
    me = sign_in(coordinator, "coordinator")

    page = body(coordinator.get(f"{API}/notifications"))
    notification_id = page["items"][0]["id"]
    marked = coordinator.post(f"{API}/notifications/{notification_id}/read", headers=csrf(me))
    assert marked.status_code == 200, marked.text
    assert body(marked)["read_at"] is not None
    assert body(coordinator.get(f"{API}/notifications"))["unread_count"] == 0

    preferences = coordinator.get(f"{API}/notification-preferences")
    assert preferences.status_code == 200, preferences.text
    assert body(preferences) == {
        "in_app_enabled": True,
        "email_available": False,
        "email_enabled": False,
    }
    unavailable = coordinator.patch(
        f"{API}/notification-preferences",
        json={"email_enabled": True},
        headers=csrf(me),
    )
    assert unavailable.status_code == 409, unavailable.text
    assert body(unavailable)["error"]["code"] == "notification_channel_unavailable"


def test_collaboration_updates_reach_only_the_request_parties(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    department_id = department_of(Actor(app_factory(), "researcher").act_as("researcher", "CS"))
    person(
        app_factory,
        "daniel",
        "Daniel Mensah",
        [{"role_code": "researcher", "department_id": department_id}],
    )
    requester = Actor(app_factory(), "daniel")
    sent = requester.client.post(
        f"{API}/research-works/{work_id}/collaboration-requests",
        json={
            "kind": "CONTRIBUTION",
            "summary": "Contribute accessibility testing",
            "plan": "Run structured usability sessions with campus transport users.",
            "asks_for": "Access to the current prototype and study protocol.",
        },
        headers=csrf(requester.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert sent.status_code == 201, sent.text
    request_id = body(sent)["id"]
    relay_outbox(database, worker_outbox_handlers(), batch_size=200)

    owner = Actor(app_factory(), "researcher")
    owner_notifications = body(owner.client.get(f"{API}/notifications"))["items"]
    requested = next(
        item for item in owner_notifications if item["type"] == "collaboration_requested"
    )
    assert requested["action_url"] == f"/collaboration?request={request_id}"

    outsider = Actor(app_factory(), "mathematician")
    assert body(outsider.client.get(f"{API}/notifications"))["items"] == []

    decided = owner.client.post(
        f"{API}/collaboration-requests/{request_id}/decision",
        json={"decision": "DECLINE", "revision_number": 1},
        headers=csrf(owner.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert decided.status_code == 200, decided.text
    relay_outbox(database, worker_outbox_handlers(), batch_size=200)
    requester_notifications = body(requester.client.get(f"{API}/notifications"))["items"]
    assert any(item["type"] == "collaboration_decided" for item in requester_notifications)


def _record_agent_connection(database: Engine, user_id: UUID) -> None:
    with database.begin() as connection:
        record_audit(
            connection,
            action="agent.connected",
            resource_type="agent_connection",
            resource_id=uuid4(),
            actor_user_id=user_id,
            actor_role="researcher",
            occurred_at=datetime.now(UTC),
        )


def _search(actor: Actor, **params: str | int) -> dict[str, Any]:
    found = actor.client.get(f"{API}/audit-records", params=params)
    assert found.status_code == 200, found.text
    return body(found)


def test_governance_audit_search_is_authorized_scoped_and_minimal(
    app_factory: AppFactory, people: dict[str, UUID], database: Engine
) -> None:
    """RM-102: only institution administrators search, split by kind of record."""
    proposal = _submit_proposal(app_factory())
    _record_agent_connection(database, people["researcher"])
    person(
        app_factory,
        "dean",
        "Dee Dean",
        [{"role_code": "faculty_administrator", "faculty_id": str(science(database))}],
    )
    person(app_factory, "ari", "Ari Archivist", [{"role_code": "research_administrator"}])

    for name in ("researcher", "coordinator", "dean"):
        refused = Actor(app_factory(), name).client.get(f"{API}/audit-records")
        assert refused.status_code == 403, (name, refused.text)
        assert body(refused)["error"]["code"] == "forbidden"

    research_admin = Actor(app_factory(), "ari")
    found = research_admin.client.get(
        f"{API}/audit-records",
        params={"action": "proposal.submitted", "target_id": str(proposal["id"])},
    )
    assert found.status_code == 200, found.text
    [item] = body(found)["items"]
    assert set(item) == {
        "id",
        "actor",
        "action",
        "target",
        "occurred_at",
        "result",
        "correlation_id",
        "via_agent",
    }
    assert item["via_agent"] is False
    assert item["actor"] == {
        "user_id": str(people["researcher"]),
        "display_name": "Rui Researcher",
        "role": "researcher",
    }
    assert item["action"] == "proposal.submitted"
    assert item["target"] == {"type": "research_proposal", "id": proposal["id"]}
    assert item["result"] == "submitted"
    assert item["correlation_id"]

    # The research administrator sees every record that isn't about accounts, the
    # organization or agents, institution-wide.
    research = _search(research_admin, page_size=100)
    actions = {entry["action"] for entry in research["items"]}
    assert {"proposal.created", "proposal.submitted"} <= actions
    assert not any(a.startswith(("identity.", "organization.", "agent.")) for a in actions)
    assert research["total"] == len(research["items"])

    # The system administrator sees exactly those.
    system = _search(Actor(app_factory(), "admin"), page_size=100)
    actions = {entry["action"] for entry in system["items"]}
    assert {"identity.signed_in", "identity.user_created", "agent.connected"} <= actions
    assert all(a.startswith(("identity.", "organization.", "agent.")) for a in actions)
    assert _search(Actor(app_factory(), "admin"), action="proposal")["total"] == 0


def test_governance_audit_filters_by_action_actor_and_pages(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    """RM-102: Action, Actor role and Actor name narrow the search; pages come from SQL."""
    _submit_proposal(app_factory())
    person(app_factory, "ari", "Ari Archivist", [{"role_code": "research_administrator"}])
    admin = Actor(app_factory(), "ari")

    by_role = _search(admin, actor_role="researcher")
    assert by_role["total"] >= 2
    assert {entry["actor"]["role"] for entry in by_role["items"]} == {"researcher"}
    assert _search(admin, actor_role="supervisor")["total"] == 0

    by_name = _search(admin, actor_name="rui RES")
    assert by_name["total"] == by_role["total"]
    assert {entry["actor"]["display_name"] for entry in by_name["items"]} == {"Rui Researcher"}
    # Wildcards are matched literally.
    assert _search(admin, actor_name="%")["total"] == 0
    assert _search(admin, actor_name="Cora")["total"] == 0

    by_action = _search(admin, action="PROPOSAL.SUB", actor_name="Rui")
    assert [entry["action"] for entry in by_action["items"]] == ["proposal.submitted"]
    by_result = _search(admin, result="Submitted", actor_role="researcher")
    assert [entry["action"] for entry in by_result["items"]] == ["proposal.submitted"]

    first = _search(admin, actor_role="researcher", page=1, page_size=1)
    second = _search(admin, actor_role="researcher", page=2, page_size=1)
    assert first["total"] == second["total"] == by_role["total"]
    assert [entry["id"] for entry in first["items"] + second["items"]] == [
        entry["id"] for entry in by_role["items"][:2]
    ]
    assert first["items"][0]["action"] == "proposal.submitted"
