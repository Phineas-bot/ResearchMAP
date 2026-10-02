"""Verified, evidence-backed recognition of research (RM-061)."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, body, csrf, error_without_request_id
from conftest import AppFactory
from research_support import Actor, approved_work, department_of, grant, person, science
from sqlalchemy import Engine, text, update
from sqlalchemy.exc import DBAPIError

from app.research_lifecycle.tables import research_works

pytestmark = pytest.mark.postgres

EVIDENCE = "Selected by the external panel from 42 final-year entries; letter on file."
AWARD = {
    "category": "AWARD",
    "title": "Best final-year project 2026",
    "awarding_body": "Faculty of Science Prize Committee",
    "achieved_on": "2026-06-30",
    "evidence_summary": EVIDENCE,
    "evidence_reference": "SCI-PRIZE-2026-07",
}
REASON = "Awarded to a different project; the committee corrected its letter."


def recognize(actor: Actor, work_id: str, key: str | None = None, **changes: Any) -> Any:
    return actor.client.post(
        f"{API}/research-works/{work_id}/recognitions",
        json=AWARD | changes,
        headers=csrf(actor.me) | {"Idempotency-Key": key or uuid4().hex},
    )


def revoke(actor: Actor, recognition_id: str, key: str | None = None, **payload: str) -> Any:
    return actor.client.post(
        f"{API}/recognitions/{recognition_id}/revoke",
        json=payload or {"reason": REASON},
        headers=csrf(actor.me) | {"Idempotency-Key": key or uuid4().hex},
    )


def coordinator(app_factory: AppFactory) -> Actor:
    return Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")


def events(database: Engine, recognition_id: str) -> list[Any]:
    with database.connect() as connection:
        return list(
            connection.execute(
                text(
                    "SELECT event_type, payload FROM outbox_events"
                    " WHERE aggregate_id = :id ORDER BY occurred_at"
                ),
                {"id": recognition_id},
            )
        )


def test_recognition_records_its_basis_and_is_visible_only_to_the_works_audience(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    output = owner.client.post(
        f"{API}/research-works/{work_id}/outputs",
        json={"output_type": "SOFTWARE", "title": "Occupancy sensor firmware"},
        headers=csrf(owner.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert output.status_code == 201, output.text
    verifier = coordinator(app_factory)

    granted = recognize(verifier, work_id, research_output_id=body(output)["id"])

    assert granted.status_code == 201, granted.text
    recognition = body(granted)
    assert recognition["research_work_id"] == work_id
    assert recognition["output"]["title"] == "Occupancy sensor firmware"
    assert recognition["category"] == "AWARD"
    assert recognition["title"] == AWARD["title"]
    assert recognition["awarding_body"] == AWARD["awarding_body"]
    assert recognition["achieved_on"] == "2026-06-30"
    assert recognition["evidence_summary"] == EVIDENCE
    assert recognition["verifier"] == {
        "id": str(people["coordinator"]),
        "display_name": "Cora Coordinator",
    }
    assert recognition["verifier_role"] == "department_coordinator"
    assert recognition["recorded_at"]
    assert recognition["status"] == "ACTIVE"
    assert not {"score", "grade", "rank", "stars"} & set(recognition)

    seen = owner.client.get(f"{API}/research-works/{work_id}/recognitions")
    assert seen.status_code == 200, seen.text
    assert body(seen)["visibility"] == "WORK_AUDIENCE"
    assert body(seen)["can_manage"] is False
    assert [item["id"] for item in body(seen)["items"]] == [recognition["id"]]
    managed = body(verifier.client.get(f"{API}/research-works/{work_id}/recognitions"))
    assert managed["can_manage"] is True

    grant(app_factory, people["coordinator"], "faculty_administrator", faculty_id=science(database))
    dean = Actor(app_factory(), "coordinator").act_as("faculty_administrator")
    assert body(dean.client.get(f"{API}/research-works/{work_id}/recognitions"))["can_manage"]

    department = department_of(owner.act_as("researcher", "CS"))
    person(
        app_factory,
        "kofi",
        "Kofi Boateng",
        [{"role_code": "researcher", "department_id": department}],
    )
    missing = owner.client.get(f"{API}/research-works/{uuid4()}/recognitions")
    for outsider in (
        Actor(app_factory(), "kofi"),
        Actor(app_factory(), "mathematician"),
        Actor(app_factory(), "admin"),
    ):
        hidden = outsider.client.get(f"{API}/research-works/{work_id}/recognitions")
        assert hidden.status_code == 404, outsider.name
        assert error_without_request_id(hidden) == error_without_request_id(missing)
        assert recognize(outsider, work_id).status_code == 404


def test_only_uninvolved_coordinators_and_deans_verify_recognition(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    self_recognized = recognize(owner, work_id)
    assert self_recognized.status_code == 403
    assert body(self_recognized)["error"]["code"] == "recognition_not_permitted"

    grant(
        app_factory,
        people["researcher"],
        "department_coordinator",
        department_id=department_of(owner),
    )
    involved = Actor(app_factory(), "researcher").act_as("department_coordinator", "CS")
    conflicted = recognize(involved, work_id)
    assert conflicted.status_code == 403
    assert body(conflicted)["error"]["code"] == "recognition_conflict_of_interest"
    assert (
        body(involved.client.get(f"{API}/research-works/{work_id}/recognitions"))["can_manage"]
        is False
    )

    with database.begin() as connection:
        connection.execute(
            update(research_works)
            .where(research_works.c.id == UUID(work_id))
            .values(status="completed")
        )
    grant(app_factory, people["coordinator"], "research_administrator")
    archivist = Actor(app_factory(), "coordinator").act_as("research_administrator")
    assert archivist.client.get(f"{API}/research-works/{work_id}/recognitions").status_code == 200
    curated = recognize(archivist, work_id)
    assert curated.status_code == 403
    assert body(curated)["error"]["code"] == "recognition_not_permitted"

    grant(app_factory, people["coordinator"], "faculty_administrator", faculty_id=science(database))
    dean = Actor(app_factory(), "coordinator").act_as("faculty_administrator")
    future = recognize(dean, work_id, achieved_on="2999-01-01")
    assert future.status_code == 422
    assert body(future)["error"]["code"] == "recognition_date_invalid"
    graded = recognize(dean, work_id, category="FIRST_CLASS_GRADE")
    assert graded.status_code == 422
    unrelated_output = recognize(dean, work_id, research_output_id=str(uuid4()))
    assert unrelated_output.status_code == 422
    assert body(unrelated_output)["error"]["code"] == "recognition_output_invalid"
    granted = recognize(dean, work_id, category="SHOWCASE_SELECTION")
    assert granted.status_code == 201, granted.text
    assert body(granted)["verifier_role"] == "faculty_administrator"


def test_retries_and_revocation_keep_one_traceable_record(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    verifier = coordinator(app_factory)
    key = uuid4().hex
    first = recognize(verifier, work_id, key)
    again = recognize(verifier, work_id, key)
    assert first.status_code == 201, first.text
    assert again.status_code == 200, again.text
    recognition_id = body(first)["id"]
    assert body(again)["id"] == recognition_id
    reused = recognize(verifier, work_id, key, title="A different award")
    assert reused.status_code == 409
    assert body(reused)["error"]["code"] == "idempotency_key_reused"
    assert len(events(database, recognition_id)) == 1

    owner = Actor(app_factory(), "researcher")
    assert revoke(owner, recognition_id).status_code == 403
    assert revoke(verifier, recognition_id, reason="too short").status_code == 422
    revoke_key = uuid4().hex
    revoked = revoke(verifier, recognition_id, revoke_key)
    assert revoked.status_code == 200, revoked.text
    assert body(revoked)["status"] == "REVOKED"
    assert body(revoked)["revoked_by"]["display_name"] == "Cora Coordinator"
    assert body(revoked)["revocation_reason"] == REASON
    assert revoke(verifier, recognition_id, revoke_key).status_code == 200
    twice = revoke(verifier, recognition_id)
    assert twice.status_code == 409
    assert body(twice)["error"]["code"] == "recognition_already_revoked"

    history = body(owner.client.get(f"{API}/research-works/{work_id}/recognitions"))["items"]
    assert [(item["id"], item["status"]) for item in history] == [(recognition_id, "REVOKED")]
    assert history[0]["revocation_reason"] is None
    assert history[0]["evidence_summary"] == EVIDENCE

    published = events(database, recognition_id)
    assert [row.event_type for row in published] == [
        "collaboration_recognition.recognition_granted",
        "collaboration_recognition.recognition_revoked",
    ]
    assert all(row.payload["notify_user_ids"] == [str(people["researcher"])] for row in published)
    with database.connect() as connection:
        audit = connection.execute(
            text("SELECT action, details FROM audit_records WHERE resource_id = :id"),
            {"id": recognition_id},
        ).all()
    assert sorted(row.action for row in audit) == ["recognition.granted", "recognition.revoked"]
    for private in (EVIDENCE, REASON, AWARD["evidence_reference"]):
        assert private not in str([row.payload for row in published])
        assert private not in str([row.details for row in audit])

    with database.connect() as connection, pytest.raises(DBAPIError):
        connection.execute(text("UPDATE recognitions SET title = 'A better-sounding award'"))
    with database.connect() as connection, pytest.raises(DBAPIError):
        connection.execute(text("DELETE FROM recognitions"))
