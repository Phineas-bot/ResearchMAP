"""Related-work checks (RM-022): scopes, corpus limits, provenance and failure states."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID

import pytest
from api_support import API, body, csrf, current_semester, error_without_request_id, sign_in
from conftest import TEST_EMBEDDER, AppFactory
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.exc import IntegrityError

from app.governance_audit.public import audit_trail
from app.intelligence.embeddings import Embedder, EmbedderProvider, ModelUnavailableError
from app.research_knowledge.jobs import knowledge_job_handlers, knowledge_outbox_handlers
from app.research_knowledge.tables import (
    knowledge_index_versions,
    proposal_overlap_analyses,
    proposal_overlap_matches,
    proposal_text_embeddings,
)
from app.system.work import background_jobs, outbox_events, relay_outbox, run_next_job

pytestmark = pytest.mark.postgres

ENERGY: dict[str, Any] = {
    "research_type": "MASTERS_THESIS",
    "title": "Low-cost sensor networks for campus energy demand",
    "abstract": (
        "Campus buildings use most of the university's electricity, but metering is monthly "
        "and building-wide. This project installs low-cost sensors to measure demand per room."
    ),
    "keywords": ["energy demand", "sensor networks"],
    "methodology_summary": (
        "Deploy wireless sensor nodes in teaching buildings and compare room readings "
        "with the main meters."
    ),
}
FORECAST: dict[str, Any] = {
    "research_type": "BSC_PROJECT",
    "title": "Forecasting electricity demand in campus buildings",
    "abstract": (
        "Facilities staff only see monthly electricity bills for campus buildings. This project "
        "forecasts hourly demand from meter readings and room sensors."
    ),
    "keywords": ["Energy demand", "forecasting"],
    "methodology_summary": (
        "Train regression models on hourly meter readings from teaching buildings and "
        "compare forecasts with measured demand."
    ),
}
LIBRARY: dict[str, Any] = {
    "research_type": "BSC_PROJECT",
    "title": "Book recommendations for the university library",
    "abstract": (
        "Students struggle to find relevant books in the library catalogue. We recommend "
        "books from anonymised borrowing histories and course reading lists."
    ),
    "keywords": ["recommender systems", "libraries"],
    "methodology_summary": "Compare collaborative filtering with content-based recommendations.",
}


def create(client: TestClient, me: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    response = client.post(
        f"{API}/proposals",
        json={"semester_id": current_semester(client)} | fields,
        headers=csrf(me),
    )
    assert response.status_code == 201, response.text
    return body(response)


def submit(client: TestClient, me: dict[str, Any], proposal: dict[str, Any]) -> None:
    response = client.post(
        f"{API}/proposals/{proposal['id']}/submit",
        json={"base_version_number": proposal["current_version_number"]},
        headers=csrf(me),
    )
    assert response.status_code == 200, response.text


def revision(proposal: dict[str, Any]) -> str:
    return str(proposal["current_revision"]["id"])


def start(client: TestClient, me: dict[str, Any], version_id: str) -> Any:
    return client.post(f"{API}/proposal-versions/{version_id}/analyses", headers=csrf(me))


def read(client: TestClient, version_id: str) -> Any:
    return client.get(f"{API}/proposal-versions/{version_id}/analysis")


def latest(client: TestClient, *proposal_ids: str) -> dict[str, Any]:
    response = client.get(f"{API}/proposal-analyses", params={"proposal_id": list(proposal_ids)})
    assert response.status_code == 200, response.text
    return {item["proposal_id"]: item["latest"] for item in body(response)["items"]}


def run_worker(database: Engine, *, embedder: Embedder | None = TEST_EMBEDDER) -> None:
    """Relay events and run every queued job, as the worker would."""

    def load() -> Embedder:
        if embedder is None:
            raise ModelUnavailableError("The model files are missing.")
        return embedder

    relay_outbox(database, knowledge_outbox_handlers())
    handlers = knowledge_job_handlers(EmbedderProvider(load))
    while run_next_job(database, handlers, worker_id="test-worker", lease_seconds=60) is not None:
        pass


def count(database: Engine, table: Any, *conditions: Any) -> int:
    with database.connect() as connection:
        return connection.execute(
            select(func.count()).select_from(table).where(*conditions)
        ).scalar_one()


def grant(
    app_factory: AppFactory, people: dict[str, UUID], role_code: str, department_id: str
) -> None:
    admin = app_factory()
    admin_me = sign_in(admin, "admin")
    response = admin.post(
        f"{API}/admin/users/{people['mathematician']}/role-assignments",
        json={"role_code": role_code, "department_id": department_id},
        headers=csrf(admin_me),
    )
    assert response.status_code in {200, 201}, response.text


def act_as(client: TestClient, me: dict[str, Any], role_code: str, department_id: str) -> None:
    assignment = next(
        role["assignment_id"]
        for role in me["roles"]
        if role["role_code"] == role_code
        and role["scope"]["department"] is not None
        and role["scope"]["department"]["id"] == department_id
    )
    response = client.put(
        f"{API}/me/active-role", json={"assignment_id": assignment}, headers=csrf(me)
    )
    assert response.status_code == 200, response.text


def department_of(me: dict[str, Any]) -> str:
    return str(me["active_role"]["scope"]["department"]["id"])


def test_a_researcher_checks_a_revision_and_reads_the_report_later(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    target = create(client, me, ENERGY)
    related = create(client, me, FORECAST)
    unrelated = create(client, me, LIBRARY)

    started = start(client, me, revision(target))
    pending = read(client, revision(target))
    run_worker(database)
    report = body(read(client, revision(target)))

    assert started.status_code == 202, started.text
    expected = {
        "version_id": revision(target),
        "version_number": 1,
        "scope": "owner",
        "origin": "request",
        "state": "queued",
        "out_of_date": False,
        "provenance": None,
        "completed_at": None,
        "failure_reference": None,
    }
    assert {key: body(started)[key] for key in expected} == expected
    assert body(pending)["state"] == "queued" and body(pending)["matches"] == []
    assert report["state"] == "completed"
    assert report["version_id"] == revision(target)
    assert report["requested_by"]["display_name"] == "Rui Researcher"
    provenance = report["provenance"]
    assert provenance["model"] == {
        "name": TEST_EMBEDDER.spec.name,
        "revision": TEST_EMBEDDER.spec.revision,
        "weights_sha256": TEST_EMBEDDER.spec.weights_sha256,
        "dimensions": TEST_EMBEDDER.spec.dimensions,
    }
    assert provenance["preprocessing_version"] == "proposal-text-v1"
    assert provenance["ranking_version"] == "overlap-ranking-v1"
    assert provenance["corpus"]["definition"] == "owner-proposals-v1"
    assert provenance["corpus"]["size"] == 2
    assert provenance["corpus"]["department_name"] is None
    first, second = report["matches"]
    assert [first["proposal_id"], second["proposal_id"]] == [related["id"], unrelated["id"]]
    assert [first["ordinal"], second["ordinal"]] == [1, 2]
    assert first["version_id"] == revision(related) and first["version_number"] == 1
    assert first["title"] == FORECAST["title"]
    assert first["researcher_name"] is None
    assert first["excerpt"].startswith("Facilities staff only see")
    assert first["shared_keywords"] == ["energy demand"]
    assert first["same_research_type"] is False
    assert first["topic"]["similarity"] > second["topic"]["similarity"]
    assert "campus buildings" in first["topic"]["shared_terms"]
    assert report["earlier_runs"] == []


def test_a_pending_check_is_reused_rather_than_queued_twice(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    target = create(client, me, ENERGY)

    first = start(client, me, revision(target))
    second = start(client, me, revision(target))

    assert (first.status_code, second.status_code) == (202, 200)
    assert body(first)["id"] == body(second)["id"]
    assert count(database, background_jobs) == 1


def test_concurrent_requests_queue_one_check(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    first, second = app_factory(), app_factory()
    first_me = sign_in(first, "researcher")
    second_me = sign_in(second, "researcher")
    target = create(first, first_me, ENERGY)

    def attempt(session: tuple[TestClient, dict[str, Any]]) -> int:
        client, me = session
        return start(client, me, revision(target)).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [(first, first_me), (second, second_me)]))

    assert sorted(results) == [200, 202]
    assert count(database, proposal_overlap_analyses) == 1


def test_submitting_queues_exactly_one_department_check(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    owner, coordinator = app_factory(), app_factory()
    owner_me = sign_in(owner, "researcher")
    target = create(owner, owner_me, ENERGY)
    submit(owner, owner_me, target)

    relay_outbox(database, knowledge_outbox_handlers())
    # A redelivered event must not queue a second check.
    with database.begin() as connection:
        connection.execute(update(outbox_events).values(published_at=None))
    run_worker(database)
    sign_in(coordinator, "coordinator")
    report = body(read(coordinator, revision(target)))

    assert count(database, proposal_overlap_analyses) == 1
    assert count(database, background_jobs) == 1
    assert report["state"] == "completed"
    assert report["scope"] == "department"
    assert report["origin"] == "submission"
    assert report["requested_by"] is None
    assert report["provenance"]["corpus"]["definition"] == "department-submitted-v1"
    assert report["provenance"]["corpus"]["department_name"] == "Computer Science"


def test_a_department_check_compares_only_the_departments_submitted_proposals(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    owner, colleague, coordinator = app_factory(), app_factory(), app_factory()
    owner_me = sign_in(owner, "researcher")
    computer_science = department_of(owner_me)
    target = create(owner, owner_me, ENERGY)
    private_draft = create(owner, owner_me, ENERGY | {"title": "A private draft on energy"})
    unrelated = create(owner, owner_me, LIBRARY)
    colleague_me = sign_in(colleague, "mathematician")
    elsewhere = create(colleague, colleague_me, ENERGY | {"title": "Energy copy in mathematics"})
    submit(colleague, colleague_me, elsewhere)
    grant(app_factory, people, "researcher", computer_science)
    colleague_me = sign_in(colleague, "mathematician")
    act_as(colleague, colleague_me, "researcher", computer_science)
    related = create(colleague, colleague_me, FORECAST)
    for client, me, proposal in (
        (owner, owner_me, target),
        (owner, owner_me, unrelated),
        (colleague, colleague_me, related),
    ):
        submit(client, me, proposal)

    run_worker(database)
    sign_in(coordinator, "coordinator")
    response = read(coordinator, revision(target))
    report = body(response)

    assert report["provenance"]["corpus"]["size"] == 2
    assert [match["proposal_id"] for match in report["matches"]] == [related["id"], unrelated["id"]]
    assert [match["researcher_name"] for match in report["matches"]] == [
        "Mia Math",
        "Rui Researcher",
    ]
    assert private_draft["current_revision"]["title"] not in response.text
    assert "Energy copy in mathematics" not in response.text


def test_an_owner_check_never_compares_other_researchers_proposals(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    owner, colleague = app_factory(), app_factory()
    owner_me = sign_in(owner, "researcher")
    computer_science = department_of(owner_me)
    target = create(owner, owner_me, ENERGY)
    grant(app_factory, people, "researcher", computer_science)
    colleague_me = sign_in(colleague, "mathematician")
    act_as(colleague, colleague_me, "researcher", computer_science)
    near_copy = create(colleague, colleague_me, ENERGY | {"title": "A colleague's energy study"})
    submit(colleague, colleague_me, near_copy)

    start(owner, owner_me, revision(target))
    run_worker(database)
    response = read(owner, revision(target))

    assert body(response)["provenance"]["corpus"]["size"] == 0
    assert body(response)["matches"] == []
    assert "colleague" not in response.text


def test_the_owner_never_sees_the_department_check(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    owner, coordinator = app_factory(), app_factory()
    owner_me = sign_in(owner, "researcher")
    target = create(owner, owner_me, ENERGY)
    submit(owner, owner_me, target)
    run_worker(database)
    sign_in(coordinator, "coordinator")

    owner_report = read(owner, revision(target))
    owner_latest = latest(owner, target["id"])
    coordinator_latest = latest(coordinator, target["id"])

    assert owner_report.status_code == 404
    assert owner_report.json()["error"]["code"] == "analysis_not_run"
    assert owner_latest == {target["id"]: None}
    assert coordinator_latest[target["id"]]["scope"] == "department"
    assert coordinator_latest[target["id"]]["state"] == "completed"


@pytest.mark.parametrize(("intruder", "expected"), [("mathematician", 404), ("admin", 403)])
def test_other_departments_and_roles_cannot_run_or_read_checks(
    app_factory: AppFactory, people: dict[str, UUID], intruder: str, expected: int
) -> None:
    owner, other = app_factory(), app_factory()
    owner_me = sign_in(owner, "researcher")
    target = create(owner, owner_me, ENERGY)
    submit(owner, owner_me, target)
    start(owner, owner_me, revision(target))
    other_me = sign_in(other, intruder)
    missing = other.get(f"{API}/proposal-versions/00000000-0000-0000-0000-000000000000/analysis")

    responses = [start(other, other_me, revision(target)), read(other, revision(target))]

    for response in responses:
        assert response.status_code == expected
        if expected == 404:
            assert error_without_request_id(response) == error_without_request_id(missing)
    if expected == 404:
        assert latest(other, target["id"]) == {}


def test_coordinators_reach_only_submitted_revisions_of_their_department(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    owner, coordinator, other = app_factory(), app_factory(), app_factory()
    owner_me = sign_in(owner, "researcher")
    draft = create(owner, owner_me, ENERGY)
    submitted = create(owner, owner_me, FORECAST)
    submit(owner, owner_me, submitted)
    coordinator_me = sign_in(coordinator, "coordinator")
    other_me = sign_in(other, "mathematician")
    grant(app_factory, people, "department_coordinator", department_of(other_me))
    other_me = sign_in(other, "mathematician")
    act_as(other, other_me, "department_coordinator", department_of(other_me))

    on_draft = start(coordinator, coordinator_me, revision(draft))
    elsewhere = start(other, other_me, revision(submitted))
    allowed = start(coordinator, coordinator_me, revision(submitted))

    assert on_draft.status_code == 404
    assert elsewhere.status_code == 404
    assert allowed.status_code == 202
    assert body(allowed)["scope"] == "department"


def test_running_a_check_needs_a_csrf_token_and_content(
    client: TestClient, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    target = create(client, me, ENERGY)
    empty = create(client, me, ENERGY | {"abstract": ""})

    without_token = client.post(f"{API}/proposal-versions/{revision(target)}/analyses")
    without_abstract = start(client, me, revision(empty))

    assert without_token.status_code == 403
    assert without_token.json()["error"]["code"] == "csrf_failed"
    assert without_abstract.status_code == 422
    assert without_abstract.json()["error"]["code"] == "analysis_needs_content"


def test_repeated_runs_keep_their_own_provenance(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    target = create(client, me, ENERGY)
    create(client, me, FORECAST)
    start(client, me, revision(target))
    run_worker(database)
    create(client, me, LIBRARY)

    rerun = start(client, me, revision(target))
    run_worker(database)
    report = body(read(client, revision(target)))

    assert rerun.status_code == 202
    (earlier,) = report["earlier_runs"]
    assert report["id"] == body(rerun)["id"]
    assert report["provenance"]["corpus"]["size"] == 2
    assert earlier["provenance"]["corpus"]["size"] == 1
    assert report["provenance"]["corpus"]["digest"] != earlier["provenance"]["corpus"]["digest"]
    assert report["provenance"]["model"] == earlier["provenance"]["model"]
    with database.connect() as connection:
        corpora = connection.execute(
            select(proposal_overlap_analyses.c.corpus).order_by(
                proposal_overlap_analyses.c.requested_at
            )
        ).scalars()
        compared = [[entry["version_id"] for entry in corpus["revisions"]] for corpus in corpora]
    assert [len(revisions) for revisions in compared] == [1, 2]
    assert compared[0][0] in compared[1]
    # Vectors are computed once per revision and field, then reused.
    assert count(database, knowledge_index_versions) == 1
    assert count(database, proposal_text_embeddings) == 6


def test_a_check_never_changes_the_proposal(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    target = create(client, me, ENERGY)
    submit(client, me, target)
    before = body(client.get(f"{API}/proposals/{target['id']}"))
    with database.connect() as connection:
        actions = [
            record.action for record in audit_trail(connection, resource_id=UUID(target["id"]))
        ]

    start(client, me, revision(target))
    run_worker(database)

    after = body(client.get(f"{API}/proposals/{target['id']}"))
    with database.connect() as connection:
        actions_after = [
            record.action for record in audit_trail(connection, resource_id=UUID(target["id"]))
        ]
    assert after == before
    assert actions_after == actions


def test_a_check_fails_visibly_when_the_model_is_unavailable_and_can_run_again(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    target = create(client, me, ENERGY)
    start(client, me, revision(target))

    run_worker(database, embedder=None)
    failed = body(read(client, revision(target)))
    retried = start(client, me, revision(target))
    run_worker(database)
    report = body(read(client, revision(target)))

    assert failed["state"] == "failed"
    assert failed["failure_reference"] == failed["id"].replace("-", "")[:8]
    assert failed["provenance"] is None
    assert retried.status_code == 202
    assert report["state"] == "completed"
    assert [run["state"] for run in report["earlier_runs"]] == ["failed"]


def test_a_new_revision_makes_the_check_out_of_date(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    target = create(client, me, ENERGY)
    start(client, me, revision(target))
    run_worker(database)
    revised = client.post(
        f"{API}/proposals/{target['id']}/versions",
        json={
            "base_version_number": 1,
            "title": ENERGY["title"],
            "abstract": ENERGY["abstract"],
            "keywords": ENERGY["keywords"],
            "methodology_summary": "A different method.",
        },
        headers=csrf(me),
    )
    assert revised.status_code == 201, revised.text

    summary = latest(client, target["id"])[target["id"]]
    on_new_revision = read(client, str(body(revised)["current_revision"]["id"]))

    assert summary["version_number"] == 1
    assert summary["reference_version_number"] == 2
    assert summary["out_of_date"] is True
    assert on_new_revision.json()["error"]["code"] == "analysis_not_run"


def test_a_match_the_reader_can_no_longer_open_is_dropped_and_the_rest_renumbered(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    owner, coordinator = app_factory(), app_factory()
    owner_me = sign_in(owner, "researcher")
    target = create(owner, owner_me, ENERGY)
    related = create(owner, owner_me, FORECAST)
    unrelated = create(owner, owner_me, LIBRARY)
    draft = create(owner, owner_me, ENERGY | {"title": "A private draft on energy"})
    for proposal in (target, related, unrelated):
        submit(owner, owner_me, proposal)
    run_worker(database)
    # Point the first match at a draft, which a coordinator may never open.
    with database.begin() as connection:
        connection.execute(
            update(proposal_overlap_matches)
            .where(proposal_overlap_matches.c.ordinal == 1)
            .values(matched_proposal_id=UUID(draft["id"]), matched_version_id=UUID(revision(draft)))
        )
    sign_in(coordinator, "coordinator")

    response = read(coordinator, revision(target))

    matches = body(response)["matches"]
    assert [match["ordinal"] for match in matches] == [1]
    assert matches[0]["proposal_id"] == unrelated["id"]
    assert "private draft" not in response.text


def test_the_latest_checks_list_is_bounded(client: TestClient, people: dict[str, UUID]) -> None:
    sign_in(client, "researcher")
    ids = [f"00000000-0000-0000-0000-{index:012d}" for index in range(51)]

    response = client.get(f"{API}/proposal-analyses", params={"proposal_id": ids})

    assert response.status_code == 422


def test_the_database_rejects_a_half_recorded_check(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    target = create(client, me, ENERGY)
    start(client, me, revision(target))

    with pytest.raises(IntegrityError), database.begin() as connection:
        connection.execute(text("UPDATE proposal_overlap_analyses SET completed_at = now()"))
    with pytest.raises(IntegrityError), database.begin() as connection:
        connection.execute(text("UPDATE proposal_overlap_analyses SET requested_by = NULL"))
