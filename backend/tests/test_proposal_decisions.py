"""Proposal decisions and ResearchWork creation (RM-023)."""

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
from sqlalchemy.exc import DBAPIError, IntegrityError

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
REASON = "Explain how occupancy data will be anonymised."
POLICY = "v1-implementation-policies@2026-09-21"


def create(client: TestClient, me: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    response = client.post(
        f"{API}/proposals",
        json=COMPLETE | {"semester_id": current_semester(client)} | overrides,
        headers=csrf(me),
    )
    assert response.status_code == 201, response.text
    return body(response)


def submit(client: TestClient, me: dict[str, Any], proposal: dict[str, Any]) -> dict[str, Any]:
    response = client.post(
        f"{API}/proposals/{proposal['id']}/submit",
        json={"base_version_number": proposal["current_version_number"]},
        headers=csrf(me),
    )
    assert response.status_code == 200, response.text
    return body(response)


def revise(client: TestClient, me: dict[str, Any], proposal: dict[str, Any], **changes: Any) -> Any:
    current = proposal["current_revision"]
    return client.post(
        f"{API}/proposals/{proposal['id']}/versions",
        json={
            "base_version_number": proposal["current_version_number"],
            "title": current["title"],
            "abstract": current["abstract"],
            "keywords": current["keywords"],
            "methodology_summary": current["methodology_summary"],
        }
        | changes,
        headers=csrf(me),
    )


def decide(
    client: TestClient,
    me: dict[str, Any],
    version_id: str,
    decision: str,
    rationale: str | None = None,
) -> Any:
    payload: dict[str, Any] = {"decision": decision}
    if rationale is not None:
        payload["rationale"] = rationale
    return client.post(
        f"{API}/proposal-versions/{version_id}/reviews", json=payload, headers=csrf(me)
    )


def revision(proposal: dict[str, Any]) -> str:
    return str(proposal["current_revision"]["id"])


def count(database: Engine, table: str) -> int:
    with database.connect() as connection:
        return connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()


def submitted_proposal(
    app_factory: AppFactory,
) -> tuple[TestClient, dict[str, Any], dict[str, Any]]:
    owner = app_factory()
    owner_me = sign_in(owner, "researcher")
    proposal = submit(owner, owner_me, create(owner, owner_me))
    return owner, owner_me, proposal


def coordinator(app_factory: AppFactory) -> tuple[TestClient, dict[str, Any]]:
    client = app_factory()
    return client, sign_in(client, "coordinator")


def grant(app_factory: AppFactory, user_id: UUID, role_code: str, department_id: str) -> None:
    admin = app_factory()
    admin_me = sign_in(admin, "admin")
    response = admin.post(
        f"{API}/admin/users/{user_id}/role-assignments",
        json={"role_code": role_code, "department_id": department_id},
        headers=csrf(admin_me),
    )
    assert response.status_code in {200, 201}, response.text


def act_as(client: TestClient, me: dict[str, Any], role_code: str) -> None:
    response = client.put(
        f"{API}/me/active-role",
        json={"assignment_id": role_assignment(me, role_code)},
        headers=csrf(me),
    )
    assert response.status_code == 200, response.text


def test_approval_creates_one_research_work_from_the_approved_revision(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    owner, _, proposal = submitted_proposal(app_factory)
    reviewer, reviewer_me = coordinator(app_factory)
    # The mutable head drifts from the revision; the ResearchWork must not follow it.
    with database.begin() as connection:
        connection.execute(
            text("UPDATE research_proposals SET title = 'Mutable head' WHERE id = :id"),
            {"id": proposal["id"]},
        )

    response = decide(reviewer, reviewer_me, revision(proposal), "approve", "  Well scoped.  ")

    assert response.status_code == 201, response.text
    decision = body(response)
    assert decision["decision"] == "approve"
    assert decision["rationale"] == "Well scoped."
    assert decision["version_number"] == 1
    assert decision["previous_status"] == "submitted"
    assert decision["next_status"] == "approved"
    assert decision["decided_by"]["display_name"] == "Cora Coordinator"
    assert decision["decided_by_role"] == "department_coordinator"
    assert decision["policy_version"] == POLICY
    work = decision["research_work"]
    assert work["title"] == COMPLETE["title"]
    assert work["research_type"] == "MASTERS_THESIS"
    assert work["status"] == "active"
    assert work["proposal_version_id"] == revision(proposal)
    detail = body(owner.get(f"{API}/proposals/{proposal['id']}"))
    assert detail["status"] == "approved"
    assert detail["decided_at"] is not None
    assert detail["research_work"]["id"] == work["id"]
    with database.connect() as connection:
        row = (
            connection.execute(
                text("SELECT * FROM research_works WHERE proposal_id = :id"), {"id": proposal["id"]}
            )
            .mappings()
            .one()
        )
        trail = {
            record.action: record
            for record in audit_trail(connection, resource_id=UUID(proposal["id"]))
        }
        work_trail = audit_trail(connection, resource_id=UUID(work["id"]))
        events = [
            event.event_type
            for event in connection.execute(
                select(outbox_events).order_by(outbox_events.c.occurred_at)
            )
        ]
    assert row["decision_id"] == UUID(decision["id"])
    assert row["proposal_version_id"] == UUID(revision(proposal))
    assert row["owner_user_id"] == people["researcher"]
    assert row["created_by"] == people["coordinator"]
    details = trail["proposal.decided"].details
    assert details["decision"] == "approve"
    assert details["previous_status"] == "submitted"
    assert details["next_status"] == "approved"
    assert details["department_id"] == reviewer_me["active_role"]["scope"]["department"]["id"]
    assert details["faculty_id"]
    assert details["policy_version"] == POLICY
    assert details["research_work_id"] == work["id"]
    assert trail["proposal.decided"].actor_role == "department_coordinator"
    assert [record.action for record in work_trail] == ["research_work.created"]
    assert work_trail[0].details["policy_version"] == POLICY
    assert {
        "research_lifecycle.research_work_created",
        "review_supervision.proposal_decided",
    } <= set(events)


def test_an_exact_retry_returns_the_recorded_outcome(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    _, _, proposal = submitted_proposal(app_factory)
    reviewer, reviewer_me = coordinator(app_factory)

    first = decide(reviewer, reviewer_me, revision(proposal), "approve", "Well scoped.")
    retry = decide(reviewer, reviewer_me, revision(proposal), "approve", "Well scoped.\r\n")

    assert (first.status_code, retry.status_code) == (201, 200)
    assert body(retry) == body(first)
    assert count(database, "research_works") == 1
    assert count(database, "proposal_decisions") == 1
    with database.connect() as connection:
        actions = [
            record.action for record in audit_trail(connection, resource_id=UUID(proposal["id"]))
        ]
    assert actions.count("proposal.decided") == 1


def test_a_changed_request_or_another_coordinator_conflicts(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    _, _, proposal = submitted_proposal(app_factory)
    reviewer, reviewer_me = coordinator(app_factory)
    decide(reviewer, reviewer_me, revision(proposal), "approve", "Well scoped.")
    grant(
        app_factory,
        people["mathematician"],
        "department_coordinator",
        reviewer_me["active_role"]["scope"]["department"]["id"],
    )
    colleague = app_factory()
    colleague_me = sign_in(colleague, "mathematician")
    act_as(colleague, colleague_me, "department_coordinator")

    changed_note = decide(reviewer, reviewer_me, revision(proposal), "approve", "Changed.")
    no_note = decide(reviewer, reviewer_me, revision(proposal), "approve")
    other_outcome = decide(reviewer, reviewer_me, revision(proposal), "reject", REASON)
    second_coordinator = decide(
        colleague, colleague_me, revision(proposal), "approve", "Well scoped."
    )

    for response in (changed_note, no_note, other_outcome, second_coordinator):
        assert response.status_code == 409, response.text
        assert response.json()["error"]["code"] == "proposal_already_decided"
    assert count(database, "research_works") == 1


def test_concurrent_approvals_create_exactly_one_research_work(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    _, _, proposal = submitted_proposal(app_factory)
    first, first_me = coordinator(app_factory)
    second, second_me = coordinator(app_factory)

    def attempt(session: tuple[TestClient, dict[str, Any]]) -> int:
        client, me = session
        return decide(client, me, revision(proposal), "approve").status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(attempt, [(first, first_me), (second, second_me)]))

    # The same coordinator in two sessions sends an identical request: one records it,
    # the other gets it back.
    assert results == [200, 201]
    assert count(database, "research_works") == 1
    assert count(database, "proposal_decisions") == 1


@pytest.mark.parametrize(
    ("decision", "rationale", "problem"),
    [
        ("reject", None, "at least 10 characters"),
        ("request_revision", "   too short   ", "at least 10 characters"),
        ("reject", "x" * 2001, "2,000 characters or fewer"),
        ("approve", "x" * 2001, "2,000 characters or fewer"),
    ],
)
def test_rationale_limits_are_enforced_without_side_effects(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    decision: str,
    rationale: str | None,
    problem: str,
) -> None:
    _, _, proposal = submitted_proposal(app_factory)
    reviewer, reviewer_me = coordinator(app_factory)

    response = decide(reviewer, reviewer_me, revision(proposal), decision, rationale)

    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "decision_invalid"
    assert problem in error["details"]["field_errors"][0]["message"]
    assert count(database, "proposal_decisions") == 0


def test_rejection_is_final_preserves_its_rationale_and_creates_no_research_work(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    owner, owner_me, proposal = submitted_proposal(app_factory)
    reviewer, reviewer_me = coordinator(app_factory)
    exactly_ten = "  " + "x" * 10 + "  "

    rejected = decide(reviewer, reviewer_me, revision(proposal), "reject", exactly_ten)
    after = body(owner.get(f"{API}/proposals/{proposal['id']}"))
    revised = revise(owner, owner_me, after, title="Try again")
    resubmitted = owner.post(
        f"{API}/proposals/{proposal['id']}/submit",
        json={"base_version_number": 1},
        headers=csrf(owner_me),
    )
    history = body(owner.get(f"{API}/proposals/{proposal['id']}/decisions"))

    assert rejected.status_code == 201, rejected.text
    assert body(rejected)["rationale"] == "x" * 10
    assert body(rejected)["research_work"] is None
    assert after["status"] == "rejected"
    assert after["decided_at"] is not None
    assert after["research_work"] is None
    assert revised.status_code == 409
    assert revised.json()["error"]["code"] == "proposal_not_editable"
    assert resubmitted.status_code == 409
    assert resubmitted.json()["error"]["code"] == "proposal_decided"
    assert [item["rationale"] for item in history["items"]] == ["x" * 10]
    assert count(database, "research_works") == 0


def test_a_revision_request_lets_the_owner_revise_and_resubmit(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    owner, owner_me, proposal = submitted_proposal(app_factory)
    reviewer, reviewer_me = coordinator(app_factory)

    requested = decide(reviewer, reviewer_me, revision(proposal), "request_revision", REASON)
    too_soon = owner.post(
        f"{API}/proposals/{proposal['id']}/submit",
        json={"base_version_number": 1},
        headers=csrf(owner_me),
    )
    current = body(owner.get(f"{API}/proposals/{proposal['id']}"))
    saved = revise(owner, owner_me, current, title="Anonymised sensor networks")
    draft_revision = str(body(saved)["current_revision"]["id"])
    coordinator_view = body(reviewer.get(f"{API}/proposals/{proposal['id']}"))
    hidden_draft = reviewer.get(f"{API}/proposal-versions/{draft_revision}")
    early_decision = decide(reviewer, reviewer_me, draft_revision, "approve")
    awaiting = body(reviewer.get(f"{API}/proposals", params={"status": "revision_requested"}))
    queue = body(reviewer.get(f"{API}/proposals"))

    assert requested.status_code == 201, requested.text
    assert body(requested)["next_status"] == "revision_requested"
    assert body(requested)["research_work"] is None
    assert too_soon.status_code == 409
    assert too_soon.json()["error"]["code"] == "resubmission_needs_new_revision"
    assert current["status"] == "revision_requested"
    assert saved.status_code == 201, saved.text
    assert coordinator_view["status"] == "revision_requested"
    assert coordinator_view["title"] == COMPLETE["title"]
    assert coordinator_view["current_revision"]["id"] == revision(proposal)
    assert hidden_draft.status_code == 404
    assert early_decision.status_code == 404
    assert [item["id"] for item in awaiting["items"]] == [proposal["id"]]
    assert queue["total"] == 0

    resubmitted = submit(owner, owner_me, body(saved))
    old_revision_again = decide(reviewer, reviewer_me, revision(proposal), "approve")
    approved = decide(reviewer, reviewer_me, draft_revision, "approve")
    history = body(owner.get(f"{API}/proposals/{proposal['id']}/decisions"))

    assert resubmitted["status"] == "submitted"
    assert resubmitted["submitted_version_number"] == 2
    # The reviewed revision already has its outcome and is no longer the one under review.
    assert old_revision_again.status_code == 404
    assert approved.status_code == 201, approved.text
    assert body(approved)["research_work"]["title"] == "Anonymised sensor networks"
    assert [item["decision"] for item in history["items"]] == ["approve", "request_revision"]
    assert history["items"][1]["rationale"] == REASON
    assert count(database, "research_works") == 1


@pytest.mark.parametrize(
    ("intruder", "expected", "code"),
    [
        ("researcher", 403, "decision_not_permitted"),
        ("mathematician", 404, "not_found"),
        ("admin", 403, "forbidden"),
    ],
)
def test_only_the_departments_coordinator_can_decide(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    intruder: str,
    expected: int,
    code: str,
) -> None:
    _, _, proposal = submitted_proposal(app_factory)
    other = app_factory()
    other_me = sign_in(other, intruder)

    response = decide(other, other_me, revision(proposal), "approve")

    assert response.status_code == expected, response.text
    assert response.json()["error"]["code"] == code
    assert count(database, "proposal_decisions") == 0


def test_other_departments_are_concealed_and_drafts_cannot_be_decided(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    owner, owner_me, proposal = submitted_proposal(app_factory)
    draft = create(owner, owner_me, title="A private draft")
    reviewer, reviewer_me = coordinator(app_factory)
    other = app_factory()
    other_me = sign_in(other, "mathematician")
    grant(
        app_factory,
        people["mathematician"],
        "department_coordinator",
        other_me["active_role"]["scope"]["department"]["id"],
    )
    other_me = sign_in(other, "mathematician")
    act_as(other, other_me, "department_coordinator")
    missing = decide(reviewer, reviewer_me, "00000000-0000-0000-0000-000000000000", "approve")

    elsewhere = decide(other, other_me, revision(proposal), "approve")
    on_draft = decide(reviewer, reviewer_me, revision(draft), "approve")
    history = other.get(f"{API}/proposals/{proposal['id']}/decisions")

    for response in (elsewhere, on_draft, history):
        assert response.status_code == 404
        assert error_without_request_id(response) == error_without_request_id(missing)
    assert "private draft" not in on_draft.text


def test_a_coordinator_cannot_decide_their_own_proposal(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    reviewer, reviewer_me = coordinator(app_factory)
    grant(
        app_factory,
        people["coordinator"],
        "researcher",
        reviewer_me["active_role"]["scope"]["department"]["id"],
    )
    reviewer_me = sign_in(reviewer, "coordinator")
    act_as(reviewer, reviewer_me, "researcher")
    own = submit(reviewer, reviewer_me, create(reviewer, reviewer_me))
    act_as(reviewer, reviewer_me, "department_coordinator")

    response = decide(reviewer, reviewer_me, revision(own), "approve")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "self_decision_forbidden"
    assert count(database, "research_works") == 0


def test_deciding_needs_a_csrf_token(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    _, _, proposal = submitted_proposal(app_factory)
    reviewer, _ = coordinator(app_factory)

    response = reviewer.post(
        f"{API}/proposal-versions/{revision(proposal)}/reviews", json={"decision": "approve"}
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"


def test_coordinators_list_proposals_by_status(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    owner, owner_me, waiting = submitted_proposal(app_factory)
    approved = submit(owner, owner_me, create(owner, owner_me, title="Approved one"))
    rejected = submit(owner, owner_me, create(owner, owner_me, title="Rejected one"))
    create(owner, owner_me, title="A private draft")
    reviewer, reviewer_me = coordinator(app_factory)
    decide(reviewer, reviewer_me, revision(approved), "approve")
    decide(reviewer, reviewer_me, revision(rejected), "reject", REASON)

    queue = body(reviewer.get(f"{API}/proposals"))
    decided = body(reviewer.get(f"{API}/proposals", params={"status": ["approved", "rejected"]}))
    drafts = body(reviewer.get(f"{API}/proposals", params={"status": "draft"}))

    assert [item["id"] for item in queue["items"]] == [waiting["id"]]
    assert {item["id"] for item in decided["items"]} == {approved["id"], rejected["id"]}
    assert decided["total"] == 2
    assert drafts["total"] == 0


def test_the_database_keeps_decisions_and_provenance_immutable(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    _, _, proposal = submitted_proposal(app_factory)
    reviewer, reviewer_me = coordinator(app_factory)
    decide(reviewer, reviewer_me, revision(proposal), "approve")

    with pytest.raises(DBAPIError), database.begin() as connection:
        connection.execute(text("UPDATE proposal_decisions SET rationale = 'Rewritten reason'"))
    with pytest.raises(DBAPIError), database.begin() as connection:
        connection.execute(text("DELETE FROM proposal_decisions"))
    with pytest.raises(DBAPIError), database.begin() as connection:
        connection.execute(text("UPDATE research_works SET decision_id = gen_random_uuid()"))
    with pytest.raises(DBAPIError), database.begin() as connection:
        connection.execute(text("DELETE FROM research_works"))
    with database.begin() as connection:
        connection.execute(text("UPDATE research_works SET status = 'completed'"))
    with pytest.raises(IntegrityError), database.begin() as connection:
        connection.execute(
            text("UPDATE research_proposals SET decided_at = NULL WHERE id = :id"),
            {"id": proposal["id"]},
        )
    with database.connect() as connection:
        assert (
            connection.execute(
                select(func.count()).select_from(text("proposal_decisions"))
            ).scalar_one()
            == 1
        )
