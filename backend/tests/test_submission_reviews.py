"""Exact-version academic review cases and append-only decisions (RM-041)."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, body, csrf, current_semester
from conftest import AppFactory
from research_support import Actor, approved_work, grant, person, science
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError
from submission_support import submitted

from app.documents_submissions.storage import SubmissionFileStore
from app.documents_submissions.tables import submission_bindings
from app.organization.public import find_department_id
from app.system.work import outbox_events, relay_outbox
from app.worker import worker_outbox_handlers

pytestmark = pytest.mark.postgres


def _supervisor(
    app_factory: AppFactory, database: Engine, work_id: str, *, local: str = "reviewer"
) -> Actor:
    with database.connect() as connection:
        department_id = str(find_department_id(connection, science(database), "CS"))
    user_id = person(
        app_factory,
        local,
        "Reviewing Supervisor",
        [{"role_code": "supervisor", "department_id": department_id}],
    )
    coordinator = Actor(app_factory(), "coordinator")
    response = coordinator.client.post(
        f"{API}/research-works/{work_id}/assignments",
        json={"role": "supervisor", "user_id": str(user_id), "team_revision": 0},
        headers=csrf(coordinator.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 201, response.text
    return Actor(app_factory(), local)


def _submitted_case(
    app_factory: AppFactory,
    database: Engine,
    store: SubmissionFileStore,
) -> tuple[str, str, Actor]:
    work_id = approved_work(app_factory)
    supervisor = _supervisor(app_factory, database, work_id)
    owner = Actor(app_factory(), "researcher")
    moved = owner.move(work_id, "START_DRAFT_SUBMISSION", 0)
    assert moved.status_code == 201, moved.text
    submitted(owner, database, store, work_id, "SUBMIT_DRAFT", 1)
    relay_outbox(database, worker_outbox_handlers(), batch_size=200)
    with database.connect() as connection:
        version_id = str(
            connection.execute(
                select(submission_bindings.c.submission_version_id).where(
                    submission_bindings.c.research_work_id == UUID(work_id)
                )
            ).scalar_one()
        )
    return work_id, version_id, supervisor


def _get(actor: Actor, path: str) -> Any:
    return actor.client.get(f"{API}{path}")


def test_exact_version_case_is_visible_only_to_the_current_reviewer(
    app_factory: AppFactory,
    database: Engine,
    submission_store: SubmissionFileStore,
    people: dict[str, UUID],
) -> None:
    work_id, version_id, supervisor = _submitted_case(app_factory, database, submission_store)

    queue = _get(supervisor, "/submission-reviews")
    assert queue.status_code == 200, queue.text
    [case] = body(queue)["items"]
    detail = body(_get(supervisor, f"/submission-reviews/{case['id']}"))

    assert case["research_work"] == {
        "id": work_id,
        "title": "Campus energy study (BSC_PROJECT)",
        "research_type": "BSC_PROJECT",
        "semester_id": current_semester(supervisor.client),
    }
    assert detail["status"] == "OPEN"
    assert detail["workflow"]["stage"] == "SUPERVISOR_REVIEW"
    assert detail["source_version"]["id"] == version_id
    assert detail["source_version"]["version_number"] == 1
    assert detail["source_version"]["filename"] == "report.pdf"
    assert len(detail["source_version"]["sha256"]) == 64
    # The reviewer reads the PDF in the browser or downloads it (RM-103).
    assert detail["source_version"]["view_url"] == f"/api/v1/submission-versions/{version_id}/view"
    assert detail["source_version"]["file_url"] == f"/api/v1/submission-versions/{version_id}/file"
    assert detail["evidence"]["compliance"]["status"] in {"PENDING", "UNAVAILABLE"}
    similarity = detail["evidence"]["similarity"]
    assert similarity["status"] == "UNAVAILABLE"
    assert similarity["reason"] == "NO_REPORT"
    assert similarity["run_status"] is None
    assert similarity["matches"] == []
    assert detail["evidence"]["ai_risk"] == {
        "status": "UNAVAILABLE",
        "reason": "NOT_IMPLEMENTED",
    }
    assert (
        _get(Actor(app_factory(), "researcher"), f"/submission-reviews/{case['id']}").status_code
        == 404
    )


def test_decision_is_idempotent_and_snapshots_separate_evidence(
    app_factory: AppFactory,
    database: Engine,
    submission_store: SubmissionFileStore,
    people: dict[str, UUID],
) -> None:
    work_id, version_id, supervisor = _submitted_case(app_factory, database, submission_store)
    [case] = body(_get(supervisor, "/submission-reviews"))["items"]
    bypass = supervisor.move(work_id, "RECOMMEND_FINAL_SUBMISSION", 2)
    assert bypass.status_code == 409
    assert bypass.json()["error"]["code"] == "review_decision_required"
    key = uuid4().hex
    payload = {
        "outcome": "APPROVE",
        "rationale": "The submitted evidence is sufficient for the next stage.",
        "workflow_revision": 2,
    }

    first = supervisor.client.post(
        f"{API}/submission-reviews/{case['id']}/decisions",
        json=payload,
        headers=csrf(supervisor.me) | {"Idempotency-Key": key},
    )
    replay = supervisor.client.post(
        f"{API}/submission-reviews/{case['id']}/decisions",
        json=payload,
        headers=csrf(supervisor.me) | {"Idempotency-Key": key},
    )

    assert first.status_code == 201, first.text
    assert replay.status_code == 200, replay.text
    assert body(first)["id"] == body(replay)["id"]
    assert body(first)["source_version_id"] == version_id
    assert body(first)["evidence_snapshot"]["combined_score"] is None
    similarity_snapshot = body(first)["evidence_snapshot"]["similarity"]
    assert similarity_snapshot["status"] == "UNAVAILABLE"
    assert similarity_snapshot["reason"] == "NO_REPORT"
    assert "target_excerpt" not in str(similarity_snapshot)
    assert body(first)["workflow_transition"] == "RECOMMEND_FINAL_SUBMISSION"
    assert body(supervisor.workflow(work_id))["current_stage"]["code"] == "FINAL_SUBMISSION"

    conflict = supervisor.client.post(
        f"{API}/submission-reviews/{case['id']}/decisions",
        json={**payload, "outcome": "REQUEST_CORRECTIONS"},
        headers=csrf(supervisor.me) | {"Idempotency-Key": key},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_key_reused"


def test_assignment_loss_revokes_case_access_immediately(
    app_factory: AppFactory,
    database: Engine,
    submission_store: SubmissionFileStore,
    people: dict[str, UUID],
) -> None:
    work_id, _version_id, supervisor = _submitted_case(app_factory, database, submission_store)
    [case] = body(_get(supervisor, "/submission-reviews"))["items"]
    coordinator = Actor(app_factory(), "coordinator")
    team = body(coordinator.client.get(f"{API}/research-works/{work_id}/team"))
    [assignment] = team["assignments"]

    ended = coordinator.client.post(
        f"{API}/research-works/{work_id}/assignments/{assignment['id']}/end",
        json={
            "reason": "A replacement reviewer is required for this submission.",
            "team_revision": 1,
        },
        headers=csrf(coordinator.me) | {"Idempotency-Key": uuid4().hex},
    )

    assert ended.status_code == 200, ended.text
    assert _get(supervisor, f"/submission-reviews/{case['id']}").status_code == 404


def test_escalation_stays_in_stage_and_dean_resolution_is_atomic_and_append_only(
    app_factory: AppFactory,
    database: Engine,
    submission_store: SubmissionFileStore,
    people: dict[str, UUID],
) -> None:
    grant(
        app_factory,
        people["mathematician"],
        "faculty_administrator",
        faculty_id=science(database),
    )
    work_id, version_id, supervisor = _submitted_case(app_factory, database, submission_store)
    [case] = body(_get(supervisor, "/submission-reviews"))["items"]
    escalated = supervisor.client.post(
        f"{API}/submission-reviews/{case['id']}/decisions",
        json={
            "outcome": "ESCALATE",
            "rationale": "Faculty governance must resolve this exceptional evidence conflict.",
            "workflow_revision": 2,
        },
        headers=csrf(supervisor.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert escalated.status_code == 201, escalated.text
    assert body(supervisor.workflow(work_id))["current_stage"]["code"] == "SUPERVISOR_REVIEW"

    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")
    escalated_case = body(_get(dean, f"/submission-reviews/{case['id']}"))
    assert escalated_case["status"] == "ESCALATED"
    assert escalated_case["allowed_outcomes"] == ["APPROVE", "REQUEST_CORRECTIONS"]
    resolved = dean.client.post(
        f"{API}/submission-reviews/{case['id']}/decisions",
        json={
            "outcome": "APPROVE",
            "rationale": (
                "Faculty governance reviewed the separate evidence and approves progression."
            ),
            "workflow_revision": 2,
        },
        headers=csrf(dean.me) | {"Idempotency-Key": uuid4().hex},
    )

    assert resolved.status_code == 201, resolved.text
    assert body(dean.workflow(work_id))["current_stage"]["code"] == "FINAL_SUBMISSION"
    with database.connect() as connection:
        events = list(
            connection.execute(
                select(outbox_events.c.payload).where(
                    outbox_events.c.event_type == "review_supervision.submission_review_decided"
                )
            ).scalars()
        )
    assert [event["outcome"] for event in events] == ["ESCALATE", "APPROVE"]
    assert all(event["submission_version_id"] == version_id for event in events)
    assert all(
        forbidden not in str(events).lower()
        for forbidden in ("rationale", "filename", "sha256", "content", "excerpt")
    )

    with pytest.raises(DBAPIError), database.begin() as connection:
        connection.execute(
            text(
                "UPDATE submission_review_decisions SET rationale = 'Changed evidence' "
                "WHERE review_case_id = :case"
            ),
            {"case": case["id"]},
        )
