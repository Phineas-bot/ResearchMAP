"""Bounded, governed collaboration and continuation requests (RM-061)."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, body, csrf, error_without_request_id
from conftest import AppFactory
from research_support import Actor, approved_work, department_of, grant, person
from sqlalchemy import Engine, text, update
from sqlalchemy.exc import DBAPIError

from app.research_lifecycle.tables import research_works

pytestmark = pytest.mark.postgres

ABSTRACT = "Campus buildings use most of the university's energy."
CONTENT = {
    "summary": "Continue your research as my final-year project",
    "plan": "Add real-time arrival announcements and test them with low-vision riders.",
    "asks_for": "Your survey questions and interview guide",
}


def complete(database: Engine, work_id: str, status: str = "completed") -> None:
    with database.begin() as connection:
        connection.execute(
            update(research_works).where(research_works.c.id == UUID(work_id)).values(status=status)
        )


def colleague(app_factory: AppFactory, local: str, name: str) -> Actor:
    """Another researcher in Computer Science."""
    department = department_of(Actor(app_factory(), "researcher").act_as("researcher", "CS"))
    person(app_factory, local, name, [{"role_code": "researcher", "department_id": department}])
    return Actor(app_factory(), local)


def user_id(database: Engine, local: str) -> UUID:
    with database.connect() as connection:
        return connection.execute(
            text("SELECT id FROM users WHERE email = :email"),
            {"email": f"{local}@researchmap.test"},
        ).scalar_one()


def send(
    actor: Actor,
    work_id: str,
    kind: str = "CONTINUATION",
    key: str | None = None,
    **changes: Any,
) -> Any:
    return actor.client.post(
        f"{API}/research-works/{work_id}/collaboration-requests",
        json={"kind": kind, **CONTENT, **changes},
        headers=csrf(actor.me) | {"Idempotency-Key": key or uuid4().hex},
    )


def sent(actor: Actor, work_id: str, kind: str = "CONTINUATION") -> dict[str, Any]:
    response = send(actor, work_id, kind)
    assert response.status_code == 201, response.text
    return body(response)


def decide(
    actor: Actor,
    request_id: str,
    decision: str,
    revision: int = 1,
    note: str | None = None,
    key: str | None = None,
) -> Any:
    payload: dict[str, Any] = {"decision": decision, "revision_number": revision}
    if note is not None:
        payload["note"] = note
    return actor.client.post(
        f"{API}/collaboration-requests/{request_id}/decision",
        json=payload,
        headers=csrf(actor.me) | {"Idempotency-Key": key or uuid4().hex},
    )


def withdraw(actor: Actor, request_id: str, key: str | None = None) -> Any:
    return actor.client.post(
        f"{API}/collaboration-requests/{request_id}/withdraw",
        headers=csrf(actor.me) | {"Idempotency-Key": key or uuid4().hex},
    )


def revise(actor: Actor, request_id: str, key: str | None = None, **changes: str) -> Any:
    return actor.client.post(
        f"{API}/collaboration-requests/{request_id}/revisions",
        json={**CONTENT, **changes},
        headers=csrf(actor.me) | {"Idempotency-Key": key or uuid4().hex},
    )


def recorded(database: Engine, request_id: str) -> dict[str, int]:
    """How many requests, transitions, audit records and events exist for a request."""
    with database.connect() as connection:
        return {
            name: connection.execute(text(sql), {"id": request_id}).scalar_one()
            for name, sql in {
                "requests": "SELECT count(*) FROM collaboration_requests WHERE id = :id",
                "transitions": "SELECT count(*) FROM collaboration_request_transitions"
                " WHERE request_id = :id",
                "audit": "SELECT count(*) FROM audit_records WHERE resource_id = :id",
                "events": "SELECT count(*) FROM outbox_events WHERE aggregate_id = :id",
            }.items()
        }


def test_only_the_intended_recipient_decides_and_everyone_else_sees_nothing(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    complete(database, work_id)
    requester = colleague(app_factory, "daniel", "Daniel Mensah")
    unrelated = colleague(app_factory, "kofi", "Kofi Boateng")
    request = sent(requester, work_id)
    request_id = request["id"]
    assert request["status"] == "PENDING"
    assert request["direction"] == "SENT"
    assert request["visibility"] == "PARTIES_ONLY"
    assert request["recipient"]["display_name"] == "Rui Researcher"

    missing = Actor(app_factory(), "researcher").client.get(
        f"{API}/collaboration-requests/{uuid4()}"
    )
    assert missing.status_code == 404
    outsiders = (
        unrelated,
        Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS"),
        Actor(app_factory(), "mathematician"),
        Actor(app_factory(), "admin"),
        # The recipient themself, while not acting as a researcher.
        Actor(app_factory(), "researcher").act_as("supervisor", "CS"),
    )
    for outsider in outsiders:
        hidden = outsider.client.get(f"{API}/collaboration-requests/{request_id}")
        assert hidden.status_code == 404, outsider.name
        assert error_without_request_id(hidden) == error_without_request_id(missing)
        refused = decide(outsider, request_id, "ACCEPT")
        assert refused.status_code == 404, outsider.name
        assert request_id not in outsider.client.get(f"{API}/collaboration-requests").text

    own = decide(requester, request_id, "ACCEPT")
    assert own.status_code == 403
    assert body(own)["error"]["code"] == "collaboration_decision_not_permitted"

    recipient = Actor(app_factory(), "researcher")
    received = recipient.client.get(f"{API}/collaboration-requests/{request_id}")
    assert received.status_code == 200, received.text
    assert body(received)["direction"] == "RECEIVED"
    assert body(received)["can_decide"] is True
    not_theirs = withdraw(recipient, request_id)
    assert not_theirs.status_code == 403
    assert body(not_theirs)["error"]["code"] == "collaboration_withdraw_not_permitted"

    accepted = decide(recipient, request_id, "ACCEPT", note="Happy to share the guide.")
    assert accepted.status_code == 200, accepted.text
    assert body(accepted)["status"] == "ACCEPTED"
    assert body(accepted)["can_decide"] is False
    # Accepting records a decision; it never allocates anyone to the work.
    with database.connect() as connection:
        team = connection.execute(
            text("SELECT user_id FROM research_participants WHERE research_work_id = :work"),
            {"work": work_id},
        ).scalars()
        assert set(team) == {people["researcher"]}


def test_requester_finds_eligible_work_as_a_minimal_card_and_tracks_the_request(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    continuation = approved_work(app_factory)
    complete(database, continuation, "archived")
    contribution = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    output = owner.client.post(
        f"{API}/research-works/{contribution}/outputs",
        json={"output_type": "SOFTWARE", "title": "Occupancy sensor firmware"},
        headers=csrf(owner.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert output.status_code == 201, output.text
    grant(
        app_factory,
        people["coordinator"],
        "department_coordinator",
        department_id=department_of(Actor(app_factory(), "mathematician")),
    )
    other_department = approved_work(app_factory, owner="mathematician", department="MATH")
    requester = colleague(app_factory, "daniel", "Daniel Mensah")
    own_work = approved_work(app_factory, owner="daniel")

    catalogue = requester.client.get(f"{API}/collaboration/eligible-works")
    assert catalogue.status_code == 200, catalogue.text
    cards = {item["research_work_id"]: item for item in body(catalogue)["items"]}
    assert set(cards) == {continuation, contribution}
    assert cards[continuation]["kind"] == "CONTINUATION"
    assert cards[contribution]["kind"] == "CONTRIBUTION"
    assert cards[contribution]["lead"]["display_name"] == "Rui Researcher"
    assert cards[contribution]["outputs"] == [
        {
            "id": body(output)["id"],
            "output_type": "SOFTWARE",
            "title": "Occupancy sensor firmware",
        }
    ]
    assert set(cards[contribution]) == {
        "research_work_id",
        "title",
        "research_type",
        "status",
        "kind",
        "registered_year",
        "lead",
        "outputs",
    }
    assert ABSTRACT not in catalogue.text
    only_continuations = requester.client.get(
        f"{API}/collaboration/eligible-works?kind=CONTINUATION"
    )
    assert [item["research_work_id"] for item in body(only_continuations)["items"]] == [
        continuation
    ]
    first_page = body(requester.client.get(f"{API}/collaboration/eligible-works?limit=1"))
    second_page = body(
        requester.client.get(
            f"{API}/collaboration/eligible-works?limit=1&cursor={first_page['next_cursor']}"
        )
    )
    assert {
        first_page["items"][0]["research_work_id"],
        second_page["items"][0]["research_work_id"],
    } == {
        continuation,
        contribution,
    }
    assert second_page["next_cursor"] is None

    assert send(requester, other_department).status_code == 404
    ineligible = send(requester, own_work, "CONTRIBUTION")
    assert ineligible.status_code == 409
    assert body(ineligible)["error"]["code"] == "collaboration_target_ineligible"
    wrong_kind = send(requester, continuation, "CONTRIBUTION")
    assert wrong_kind.status_code == 409
    assert body(wrong_kind)["error"]["code"] == "collaboration_kind_ineligible"
    foreign_output = send(requester, continuation, research_output_id=body(output)["id"])
    assert foreign_output.status_code == 422
    assert body(foreign_output)["error"]["code"] == "collaboration_output_invalid"

    offer = send(requester, contribution, "CONTRIBUTION", research_output_id=body(output)["id"])
    assert offer.status_code == 201, offer.text
    assert body(offer)["output"]["title"] == "Occupancy sensor firmware"
    ask = sent(requester, continuation)

    outbox = body(requester.client.get(f"{API}/collaboration-requests?box=sent"))
    assert outbox["counts"] == {"all": 2, "received": 0, "sent": 2, "needs_decision": 0}
    assert [item["id"] for item in outbox["items"]] == [ask["id"], body(offer)["id"]]
    assert all(item["status"] == "PENDING" for item in outbox["items"])
    assert all(item["history"] == [] for item in outbox["items"])

    recipient = Actor(app_factory(), "researcher")
    inbox = body(recipient.client.get(f"{API}/collaboration-requests?box=received"))
    assert inbox["counts"] == {"all": 2, "received": 2, "sent": 0, "needs_decision": 2}
    for_work = recipient.client.get(f"{API}/research-works/{continuation}/collaboration-requests")
    assert [item["id"] for item in body(for_work)["items"]] == [ask["id"]]
    mathematician = Actor(app_factory(), "mathematician")
    assert (
        mathematician.client.get(
            f"{API}/research-works/{continuation}/collaboration-requests"
        ).status_code
        == 404
    )

    detail = body(requester.client.get(f"{API}/collaboration-requests/{ask['id']}"))
    assert [step["action"] for step in detail["history"]] == ["REQUESTED"]
    assert detail["revision"]["summary"] == CONTENT["summary"]


def test_retries_never_duplicate_requests_decisions_audit_or_events(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    complete(database, work_id)
    requester = colleague(app_factory, "daniel", "Daniel Mensah")
    key = uuid4().hex

    first = send(requester, work_id, key=key)
    again = send(requester, work_id, key=key)
    assert first.status_code == 201, first.text
    assert again.status_code == 200, again.text
    assert body(again)["id"] == body(first)["id"]
    request_id = body(first)["id"]
    assert recorded(database, request_id) == {
        "requests": 1,
        "transitions": 1,
        "audit": 1,
        "events": 1,
    }
    reused = send(requester, work_id, key=key, summary="A different proposal entirely")
    assert reused.status_code == 409
    assert body(reused)["error"]["code"] == "idempotency_key_reused"
    duplicate = send(requester, work_id)
    assert duplicate.status_code == 409
    assert body(duplicate)["error"]["code"] == "collaboration_request_open"

    recipient = Actor(app_factory(), "researcher")
    decision_key = uuid4().hex
    declined = decide(recipient, request_id, "DECLINE", note="Not this term.", key=decision_key)
    replayed = decide(recipient, request_id, "DECLINE", note="Not this term.", key=decision_key)
    assert declined.status_code == 200, declined.text
    assert replayed.status_code == 200, replayed.text
    assert body(replayed)["status"] == "DECLINED"
    assert recorded(database, request_id) == {
        "requests": 1,
        "transitions": 2,
        "audit": 2,
        "events": 2,
    }
    late = decide(recipient, request_id, "ACCEPT")
    assert late.status_code == 409
    assert body(late)["error"]["code"] == "collaboration_request_closed"
    other_action = decide(recipient, request_id, "ACCEPT", key=decision_key)
    assert other_action.status_code == 409
    assert body(other_action)["error"]["code"] == "idempotency_key_reused"

    # A closed request no longer blocks a new one about the same work.
    renewed = send(requester, work_id)
    assert renewed.status_code == 201, renewed.text
    withdraw_key = uuid4().hex
    assert withdraw(requester, body(renewed)["id"], withdraw_key).status_code == 200
    assert withdraw(requester, body(renewed)["id"], withdraw_key).status_code == 200
    assert recorded(database, body(renewed)["id"])["events"] == 2
    closed = withdraw(requester, body(renewed)["id"])
    assert closed.status_code == 409
    assert body(closed)["error"]["code"] == "collaboration_request_closed"
    assert decide(recipient, body(renewed)["id"], "ACCEPT").status_code == 409


def test_clarification_is_a_bounded_structured_loop_on_exact_revisions(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    complete(database, work_id)
    requester = colleague(app_factory, "daniel", "Daniel Mensah")
    recipient = Actor(app_factory(), "researcher")
    request_id = sent(requester, work_id)["id"]

    unasked = decide(recipient, request_id, "REQUEST_CLARIFICATION")
    assert unasked.status_code == 422
    assert body(unasked)["error"]["code"] == "collaboration_question_required"
    early = revise(requester, request_id)
    assert early.status_code == 409
    assert body(early)["error"]["code"] == "collaboration_revision_not_requested"

    for round_number in (1, 2):
        asked = decide(
            recipient,
            request_id,
            "REQUEST_CLARIFICATION",
            revision=round_number,
            note=f"Which transit feed will you use? ({round_number})",
        )
        assert asked.status_code == 200, asked.text
        assert body(asked)["status"] == "CLARIFICATION_REQUESTED"
        assert body(asked)["clarification_rounds"] == round_number
        waiting = decide(recipient, request_id, "ACCEPT", revision=round_number)
        assert waiting.status_code == 409
        assert body(waiting)["error"]["code"] == "collaboration_awaiting_clarification"
        not_theirs = revise(recipient, request_id)
        assert not_theirs.status_code == 403
        answered = revise(
            requester,
            request_id,
            plan=f"Use the city's open transit feed, revision {round_number}.",
        )
        assert answered.status_code == 200, answered.text
        assert body(answered)["status"] == "PENDING"
        assert body(answered)["revision"]["number"] == round_number + 1

    stale = decide(recipient, request_id, "ACCEPT", revision=1)
    assert stale.status_code == 409
    assert body(stale)["error"]["code"] == "collaboration_request_changed"
    assert body(stale)["error"]["details"] == {"current_revision": 3}
    detail = body(recipient.client.get(f"{API}/collaboration-requests/{request_id}"))
    assert detail["can_request_clarification"] is False
    limit = decide(
        recipient, request_id, "REQUEST_CLARIFICATION", revision=3, note="One more question?"
    )
    assert limit.status_code == 409
    assert body(limit)["error"]["code"] == "collaboration_clarification_limit"

    declined = decide(recipient, request_id, "DECLINE", revision=3)
    assert declined.status_code == 200, declined.text
    history = body(requester.client.get(f"{API}/collaboration-requests/{request_id}"))["history"]
    assert [(step["action"], step["revision_number"]) for step in history] == [
        ("REQUESTED", 1),
        ("CLARIFICATION_REQUESTED", 1),
        ("REVISED", 2),
        ("CLARIFICATION_REQUESTED", 2),
        ("REVISED", 3),
        ("DECLINED", 3),
    ]
    assert history[1]["note"] == "Which transit feed will you use? (1)"
    assert history[1]["actor"]["display_name"] == "Rui Researcher"


def test_history_is_auditable_without_exposing_private_request_content(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    complete(database, work_id)
    requester = colleague(app_factory, "daniel", "Daniel Mensah")
    recipient = Actor(app_factory(), "researcher")
    request_id = sent(requester, work_id)["id"]
    question = "Will you share the interview recordings?"
    assert decide(recipient, request_id, "REQUEST_CLARIFICATION", note=question).status_code == 200
    assert revise(requester, request_id, asks_for="Only the survey questions").status_code == 200
    reason = "My participants did not consent to sharing."
    assert decide(recipient, request_id, "DECLINE", revision=2, note=reason).status_code == 200

    with database.connect() as connection:
        audit = connection.execute(
            text(
                "SELECT action, actor_user_id, details FROM audit_records"
                " WHERE resource_id = :id ORDER BY occurred_at, action"
            ),
            {"id": request_id},
        ).all()
        events = connection.execute(
            text(
                "SELECT event_type, payload FROM outbox_events"
                " WHERE aggregate_id = :id ORDER BY occurred_at"
            ),
            {"id": request_id},
        ).all()
    assert [row.action for row in audit] == [
        "collaboration_request.requested",
        "collaboration_request.clarification_requested",
        "collaboration_request.revised",
        "collaboration_request.declined",
    ]
    daniel = user_id(database, "daniel")
    assert [row.actor_user_id for row in audit] == [
        daniel,
        people["researcher"],
        daniel,
        people["researcher"],
    ]
    assert audit[-1].details["from_status"] == "PENDING"
    assert audit[-1].details["to_status"] == "DECLINED"
    assert [row.event_type for row in events] == [
        "collaboration_recognition.collaboration_requested",
        "collaboration_recognition.collaboration_decided",
        "collaboration_recognition.collaboration_request_revised",
        "collaboration_recognition.collaboration_decided",
    ]
    assert [row.payload["notify_user_ids"] for row in events] == [
        [str(people["researcher"])],
        [str(daniel)],
        [str(people["researcher"])],
        [str(daniel)],
    ]
    assert len({row.payload["transition_id"] for row in events}) == 4
    private = (*CONTENT.values(), question, reason, "Only the survey questions")
    for text_value in private:
        assert text_value not in str([row.details for row in audit])
        assert text_value not in str([row.payload for row in events])

    # Request content and history are immutable evidence.
    with database.connect() as connection, pytest.raises(DBAPIError):
        connection.execute(
            text("UPDATE collaboration_request_revisions SET summary = 'Rewritten history'")
        )
    with database.connect() as connection, pytest.raises(DBAPIError):
        connection.execute(text("DELETE FROM collaboration_request_transitions"))


def test_collaboration_requires_the_researcher_role(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    complete(database, work_id)
    supervisor = Actor(app_factory(), "researcher").act_as("supervisor", "CS")
    for path in (f"{API}/collaboration-requests", f"{API}/collaboration/eligible-works"):
        refused = supervisor.client.get(path)
        assert refused.status_code == 403
        assert body(refused)["error"]["code"] == "collaboration_researcher_role_required"
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")
    assert send(coordinator, work_id).status_code == 403
