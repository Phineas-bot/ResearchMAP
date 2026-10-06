from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from api_support import API, body, csrf, sign_in
from conftest import AppFactory
from fastapi.testclient import TestClient
from research_support import Actor, approved_work, department_of, person
from sqlalchemy import Engine, select, update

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


def test_governance_audit_search_is_authorized_scoped_and_minimal(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    proposal = _submit_proposal(app_factory())

    coordinator = app_factory()
    sign_in(coordinator, "coordinator")
    found = coordinator.get(
        f"{API}/audit-records",
        params={"action": "proposal.submitted", "target_id": str(proposal["id"])},
    )
    assert found.status_code == 200, found.text
    item = body(found)["items"][0]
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
    assert item["actor"]["user_id"] is not None
    assert item["action"] == "proposal.submitted"
    assert item["target"] == {"type": "research_proposal", "id": proposal["id"]}
    assert item["result"] == "submitted"
    assert item["correlation_id"]

    researcher = app_factory()
    sign_in(researcher, "researcher")
    forbidden = researcher.get(f"{API}/audit-records")
    assert forbidden.status_code == 403, forbidden.text

    administrator = app_factory()
    sign_in(administrator, "admin")
    identity_only = administrator.get(f"{API}/audit-records")
    assert identity_only.status_code == 200, identity_only.text
    assert body(identity_only)["items"]
    assert all(
        entry["action"].startswith(("identity.", "organization."))
        for entry in body(identity_only)["items"]
    )
