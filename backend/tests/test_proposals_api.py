from typing import Any
from uuid import UUID, uuid4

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
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.governance_audit.public import audit_trail

pytestmark = pytest.mark.postgres

DRAFT: dict[str, Any] = {
    "research_type": "BSC_PROJECT",
    "title": "Mapping campus energy use",
    "abstract": "We measure and model building energy demand.",
    "keywords": ["energy", "sensors"],
    "methodology_summary": "Sensor deployment and regression models.",
}


def create(client: TestClient, me: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    response = client.post(
        f"{API}/proposals",
        json=DRAFT | {"semester_id": current_semester(client)} | overrides,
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


def test_researcher_creates_and_resumes_a_draft(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")

    created = create(client, me)

    assert created["status"] == "draft"
    assert created["current_version_number"] == 1
    assert created["department"]["code"] == "CS"
    assert created["current_revision"]["keywords"] == ["energy", "sensors"]
    listed = body(client.get(f"{API}/proposals"))
    assert [item["id"] for item in listed["items"]] == [created["id"]]
    assert listed["total"] == 1
    resumed = body(client.get(f"{API}/proposals/{created['id']}"))
    assert resumed["current_revision"]["title"] == DRAFT["title"]
    with database.connect() as connection:
        trail = audit_trail(connection, resource_id=UUID(created["id"]))
    assert [record.action for record in trail] == ["proposal.created"]


def test_saved_revisions_are_ordered_and_earlier_ones_stay_readable(
    client: TestClient, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    first = create(client, me)

    second = revise(client, me, first, title="Mapping campus energy demand")
    assert second.status_code == 201
    third = revise(client, me, body(second), keywords=["energy", "demand", "buildings"])
    assert third.status_code == 201

    latest = body(third)
    assert latest["current_version_number"] == 3
    assert latest["title"] == "Mapping campus energy demand"
    assert [r["version_number"] for r in latest["revisions"]] == [1, 2, 3]
    original = body(client.get(f"{API}/proposal-versions/{latest['revisions'][0]['id']}"))
    assert original["title"] == DRAFT["title"]
    assert original["keywords"] == DRAFT["keywords"]
    listed = body(client.get(f"{API}/proposals"))["items"][0]
    assert listed["current_version_number"] == 3
    assert listed["title"] == "Mapping campus energy demand"


def test_stale_and_unchanged_saves_are_rejected(
    client: TestClient, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    first = create(client, me)
    assert revise(client, me, first, title="A newer title").status_code == 201

    stale = revise(client, me, first, title="Edited in an old tab")
    current = body(client.get(f"{API}/proposals/{first['id']}"))
    unchanged = revise(client, me, current)

    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "stale_revision"
    assert unchanged.status_code == 409
    assert unchanged.json()["error"]["code"] == "revision_unchanged"
    assert current["current_version_number"] == 2


def test_revisions_are_immutable_in_the_database(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    create(client, sign_in(client, "researcher"))

    with pytest.raises(DBAPIError, match="append-only"), database.begin() as connection:
        connection.execute(text("UPDATE proposal_versions SET title = 'rewritten'"))
    with pytest.raises(DBAPIError, match="append-only"), database.begin() as connection:
        connection.execute(text("DELETE FROM proposal_versions"))


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"title": "   "}, "body.title"),
        ({"research_type": "PHD"}, "body.research_type"),
        ({"keywords": [f"k{i}" for i in range(11)]}, "body.keywords"),
        ({"keywords": ["Energy", "energy"]}, "body.keywords"),
        ({"owner_user_id": str(uuid4())}, "body.owner_user_id"),
    ],
    ids=["blank-title", "unknown-type", "too-many-keywords", "duplicate-keywords", "extra"],
)
def test_invalid_drafts_are_rejected_with_field_errors(
    client: TestClient, people: dict[str, UUID], overrides: dict[str, Any], field: str
) -> None:
    me = sign_in(client, "researcher")

    response = client.post(
        f"{API}/proposals",
        json=DRAFT | {"semester_id": current_semester(client)} | overrides,
        headers=csrf(me),
    )

    assert response.status_code == 422
    errors: list[dict[str, str]] = body(response)["error"]["details"]["field_errors"]
    fields = [error["field"] for error in errors]
    assert any(name.startswith(field) for name in fields)
    assert body(client.get(f"{API}/proposals"))["total"] == 0


@pytest.mark.parametrize("intruder", ["mathematician", "coordinator"])
def test_other_users_cannot_discover_or_access_a_draft(
    app_factory: AppFactory, people: dict[str, UUID], intruder: str
) -> None:
    owner, other = app_factory(), app_factory()
    owner_me = sign_in(owner, "researcher")
    proposal = create(owner, owner_me)
    version_id = proposal["current_revision"]["id"]
    other_me = sign_in(other, intruder)
    missing = other.get(f"{API}/proposals/{uuid4()}")

    # A coordinator reads only submitted proposals, so a draft is invisible to them too.
    assert body(other.get(f"{API}/proposals"))["items"] == []
    for response in (
        other.get(f"{API}/proposals/{proposal['id']}"),
        other.get(f"{API}/proposal-versions/{version_id}"),
    ):
        assert response.status_code == 404
        assert error_without_request_id(response) == error_without_request_id(missing)
        assert "campus energy" not in response.text
    hijack = revise(other, other_me, proposal, title="Hijacked")
    # Other researchers cannot tell the draft exists; coordinators cannot write at all.
    assert hijack.status_code == (403 if intruder == "coordinator" else 404)
    assert "campus energy" not in hijack.text
    assert body(owner.get(f"{API}/proposals/{proposal['id']}"))["current_version_number"] == 1


def test_the_owner_must_act_in_their_drafting_role(
    client: TestClient, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    proposal = create(client, me)
    supervisor = role_assignment(me, "supervisor")

    client.put(f"{API}/me/active-role", json={"assignment_id": supervisor}, headers=csrf(me))

    denied = client.get(f"{API}/proposals/{proposal['id']}")
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "forbidden"


def test_unauthenticated_and_csrf_less_requests_are_rejected(
    client: TestClient, people: dict[str, UUID]
) -> None:
    assert client.get(f"{API}/proposals").status_code == 401
    sign_in(client, "researcher")

    response = client.post(f"{API}/proposals", json=DRAFT)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"
