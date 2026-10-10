"""Researchers propose classifications; scoped staff verify or reject them (RM-096)."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, body, csrf
from conftest import AppFactory
from research_support import Actor, approved_work, grant, person, science
from sqlalchemy import Engine, select, text
from test_graph_projection import MemoryGraph

from app.governance_audit.public import audit_trail
from app.identity.public import utc_now
from app.organization.public import find_department_id
from app.research_knowledge.coverage import _classifications  # pyright: ignore[reportPrivateUsage]
from app.research_knowledge.graph_operations import rebuild_graph, reconcile_graph
from app.research_knowledge.graph_projection import authoritative_snapshot
from app.research_knowledge.public import verified_research_areas
from app.research_knowledge.tables import graph_projection_states

pytestmark = pytest.mark.postgres


def terms(database: Engine) -> dict[str, str]:
    """Active and inactive research areas and technologies, by name."""
    rows = {
        "Building energy": ("research_areas", True),
        "Water quality": ("research_areas", True),
        "Retired area": ("research_areas", False),
        "LoRaWAN": ("technologies", True),
        "Zigbee": ("technologies", True),
    }
    ids: dict[str, str] = {}
    with database.begin() as connection:
        for name, (table, active) in rows.items():
            term_id = uuid4()
            connection.execute(
                text(
                    f"INSERT INTO {table} (id, code, name, active, created_at) "
                    "VALUES (:id, :code, :name, :active, now())"
                ),
                {
                    "id": term_id,
                    "code": name.upper().replace(" ", "-"),
                    "name": name,
                    "active": active,
                },
            )
            ids[name] = str(term_id)
    return ids


def classifications(actor: Actor, work_id: str) -> Any:
    return actor.client.get(f"{API}/research-works/{work_id}/classifications")


def propose(actor: Actor, work_id: str, kind: str, term_id: str) -> Any:
    return actor.client.post(
        f"{API}/research-works/{work_id}/classifications",
        json={"kind": kind, "term_id": term_id},
        headers=csrf(actor.me),
    )


def decide(
    actor: Actor, work_id: str, kind: str, entry_id: str, decision: str, note: str | None = None
) -> Any:
    payload: dict[str, Any] = {"decision": decision}
    if note is not None:
        payload["note"] = note
    return actor.client.post(
        f"{API}/research-works/{work_id}/classifications/{kind}/{entry_id}/decision",
        json=payload,
        headers=csrf(actor.me),
    )


def withdraw(actor: Actor, work_id: str, kind: str, entry_id: str) -> Any:
    return actor.client.delete(
        f"{API}/research-works/{work_id}/classifications/{kind}/{entry_id}",
        headers=csrf(actor.me),
    )


def code(response: Any) -> str:
    return response.json()["error"]["code"]


def queued_digest(database: Engine, work_id: str) -> str | None:
    with database.connect() as connection:
        return connection.execute(
            select(graph_projection_states.c.desired_digest).where(
                graph_projection_states.c.research_work_id == UUID(work_id)
            )
        ).scalar_one_or_none()


def test_researchers_propose_and_scoped_staff_decide_with_audit(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    ids = terms(database)
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")

    start = body(classifications(owner, work_id))
    assert (start["can_propose"], start["can_decide"]) == (True, False)
    assert [item["name"] for item in start["options"]["research_areas"]] == [
        "Building energy",
        "Water quality",
    ]
    assert start["research_areas"] == start["technologies"] == []

    proposed = propose(owner, work_id, "research-areas", ids["Building energy"])
    assert proposed.status_code == 201, proposed.text
    area = body(proposed)
    assert area["state"] == "UNVERIFIED"
    assert area["source_type"] == "RESEARCHER_PROPOSAL"
    assert area["proposed_by"]["display_name"] == "Rui Researcher"
    assert area["decided_by"] is None
    retired = propose(owner, work_id, "research-areas", ids["Retired area"])
    assert (retired.status_code, code(retired)) == (422, "invalid_term")
    again = propose(owner, work_id, "research-areas", ids["Building energy"])
    assert (again.status_code, code(again)) == (409, "classification_exists")
    technology = body(propose(owner, work_id, "technologies", ids["LoRaWAN"]))

    # Unverified proposals change nothing downstream.
    with database.connect() as connection:
        assert verified_research_areas(connection, UUID(work_id)) == ()
    before_decision = queued_digest(database, work_id)

    staff_view = body(classifications(coordinator, work_id))
    assert (staff_view["can_propose"], staff_view["can_decide"]) == (False, True)
    assert staff_view["options"] == {"research_areas": [], "technologies": []}

    verified = decide(coordinator, work_id, "research-areas", area["id"], "VERIFY", "  Fits  ")
    assert verified.status_code == 200, verified.text
    assert body(verified)["state"] == "VERIFIED"
    assert body(verified)["decided_by"]["display_name"] == "Cora Coordinator"
    assert body(verified)["note"] == "Fits"
    assert body(verified)["decided_at"] is not None
    rejected = decide(coordinator, work_id, "technologies", technology["id"], "REJECT", "Not used")
    assert body(rejected)["state"] == "REJECTED"
    assert body(rejected)["decided_by"]["display_name"] == "Cora Coordinator"
    assert queued_digest(database, work_id) != before_decision

    twice = decide(coordinator, work_id, "research-areas", area["id"], "VERIFY")
    assert (twice.status_code, code(twice)) == (409, "classification_already_decided")
    # D1: a rejected term stays rejected unless staff reconsider it.
    reproposed = propose(owner, work_id, "technologies", ids["LoRaWAN"])
    assert (reproposed.status_code, code(reproposed)) == (409, "classification_rejected")
    decided = withdraw(owner, work_id, "research-areas", area["id"])
    assert (decided.status_code, code(decided)) == (409, "classification_decided")

    water = body(propose(owner, work_id, "research-areas", ids["Water quality"]))
    assert withdraw(owner, work_id, "research-areas", water["id"]).status_code == 204
    assert withdraw(owner, work_id, "research-areas", water["id"]).status_code == 404

    # Staff may reverse a decision; the entry keeps its proposer and stays as history.
    reconsidered = decide(coordinator, work_id, "technologies", technology["id"], "VERIFY")
    assert body(reconsidered)["state"] == "VERIFIED"
    final = body(classifications(owner, work_id))
    assert [(item["term"]["name"], item["state"]) for item in final["research_areas"]] == [
        ("Building energy", "VERIFIED")
    ]
    assert final["technologies"][0]["proposed_by"]["display_name"] == "Rui Researcher"

    with database.connect() as connection:
        area_trail = audit_trail(connection, resource_id=UUID(area["id"]))
        technology_trail = audit_trail(connection, resource_id=UUID(technology["id"]))
        water_trail = audit_trail(connection, resource_id=UUID(water["id"]))
    assert [record.action for record in area_trail] == [
        "classification.proposed",
        "classification.verified",
    ]
    assert area_trail[1].details["note"] == "Fits"
    assert area_trail[1].actor_role == "department_coordinator"
    assert [record.action for record in technology_trail] == [
        "classification.proposed",
        "classification.rejected",
        "classification.verified",
    ]
    assert technology_trail[2].details["before"] == "REJECTED"
    assert [record.action for record in water_trail] == [
        "classification.proposed",
        "classification.withdrawn",
    ]


def test_renaming_a_verified_technology_reprojects_its_works(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    ids = terms(database)
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    entry = body(propose(owner, work_id, "technologies", ids["LoRaWAN"]))
    assert decide(coordinator, work_id, "technologies", entry["id"], "VERIFY").status_code == 200
    before = queued_digest(database, work_id)

    person(app_factory, "ari", "Ari Archivist", [{"role_code": "research_administrator"}])
    curator = Actor(app_factory(), "ari")
    renamed = curator.client.patch(
        f"{API}/admin/taxonomy/technologies/{ids['LoRaWAN']}",
        json={"name": "LoRaWAN 1.1"},
        headers=csrf(curator.me),
    )
    assert renamed.status_code == 200, renamed.text

    with database.connect() as connection:
        snapshot = authoritative_snapshot(connection, UUID(work_id))
    assert snapshot is not None
    technology = next(node for node in snapshot.nodes if node.label == "Technology")
    assert technology.properties["name"] == "LoRaWAN 1.1"
    assert queued_digest(database, work_id) == snapshot.digest != before


def test_verification_needs_an_active_term_and_rejection_does_not(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    ids = terms(database)
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    first = body(propose(owner, work_id, "research-areas", ids["Building energy"]))
    second = body(propose(owner, work_id, "research-areas", ids["Water quality"]))
    with database.begin() as connection:
        connection.execute(text("UPDATE research_areas SET active = false"))

    refused = decide(coordinator, work_id, "research-areas", first["id"], "VERIFY")
    assert (refused.status_code, code(refused)) == (422, "term_inactive")
    assert decide(coordinator, work_id, "research-areas", second["id"], "REJECT").status_code == 200


@pytest.fixture
def supervisor(app_factory: AppFactory, database: Engine, people: dict[str, UUID]) -> UUID:
    with database.connect() as connection:
        cs = find_department_id(connection, science(database), "CS")
    return person(
        app_factory,
        "sam",
        "Sam Supervisor",
        [{"role_code": "supervisor", "department_id": str(cs)}],
    )


def test_who_may_propose_decide_or_only_read(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], supervisor: UUID
) -> None:
    ids = terms(database)
    grant(
        app_factory, people["mathematician"], "faculty_administrator", faculty_id=science(database)
    )
    work_id = approved_work(app_factory)
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    assigned = coordinator.client.post(
        f"{API}/research-works/{work_id}/assignments",
        json={"role": "supervisor", "user_id": str(supervisor), "team_revision": 0},
        headers=csrf(coordinator.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert assigned.status_code == 201, assigned.text
    owner = Actor(app_factory(), "researcher")
    entry = body(propose(owner, work_id, "research-areas", ids["Building energy"]))
    other = body(propose(owner, work_id, "research-areas", ids["Water quality"]))

    # A supervisor reads but neither proposes nor decides.
    sam = Actor(app_factory(), "sam")
    assert body(classifications(sam, work_id))["can_propose"] is False
    no_proposal = propose(sam, work_id, "technologies", ids["LoRaWAN"])
    assert (no_proposal.status_code, code(no_proposal)) == (
        403,
        "classification_proposal_not_permitted",
    )
    no_decision = decide(sam, work_id, "research-areas", entry["id"], "VERIFY")
    assert (no_decision.status_code, code(no_decision)) == (
        403,
        "classification_decision_not_permitted",
    )
    # The owner proposes but doesn't decide.
    own = decide(owner, work_id, "research-areas", entry["id"], "VERIFY")
    assert (own.status_code, code(own)) == (403, "classification_decision_not_permitted")
    # Coordinators may not propose.
    staff_proposal = propose(coordinator, work_id, "technologies", ids["LoRaWAN"])
    assert staff_proposal.status_code == 403

    # Another department's researcher, an unassigned reviewer and the system administrator
    # can't see the work.
    with database.connect() as connection:
        cs = find_department_id(connection, science(database), "CS")
    person(
        app_factory, "rex", "Rex Reviewer", [{"role_code": "supervisor", "department_id": str(cs)}]
    )
    outsider = Actor(app_factory(), "mathematician").act_as("researcher")
    reviewer = Actor(app_factory(), "rex")
    admin = Actor(app_factory(), "admin")
    for actor in (outsider, reviewer, admin):
        assert classifications(actor, work_id).status_code == 404
        assert propose(actor, work_id, "technologies", ids["LoRaWAN"]).status_code == 404
        assert decide(actor, work_id, "research-areas", entry["id"], "VERIFY").status_code == 404
    # The public must sign in.
    anonymous = app_factory()
    assert anonymous.get(f"{API}/research-works/{work_id}/classifications").status_code == 401

    # The faculty's administrator (Dean) decides within their faculty.
    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")
    assert propose(dean, work_id, "technologies", ids["LoRaWAN"]).status_code == 403
    assert decide(dean, work_id, "research-areas", entry["id"], "VERIFY").status_code == 200
    # An entry of another work is not found through this one.
    elsewhere = approved_work(app_factory)
    assert decide(dean, elsewhere, "research-areas", other["id"], "VERIFY").status_code == 404


def test_staff_who_take_part_decide_nothing_on_that_work(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    ids = terms(database)
    with database.connect() as connection:
        cs = find_department_id(connection, science(database), "CS")
    grant(app_factory, people["coordinator"], "researcher", department_id=str(cs))
    work_id = approved_work(app_factory)
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    added = coordinator.client.post(
        f"{API}/research-works/{work_id}/participants",
        json={"user_id": str(people["coordinator"]), "team_revision": 0},
        headers=csrf(coordinator.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert added.status_code == 201, added.text
    owner = Actor(app_factory(), "researcher")
    entry = body(propose(owner, work_id, "research-areas", ids["Building energy"]))

    as_staff = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    refused = decide(as_staff, work_id, "research-areas", entry["id"], "VERIFY")
    assert (refused.status_code, code(refused)) == (403, "classification_self_decision_forbidden")
    assert body(classifications(as_staff, work_id))["can_decide"] is False
    # As a co-researcher they propose instead.
    as_researcher = Actor(app_factory(), "coordinator").act_as("researcher")
    assert propose(as_researcher, work_id, "technologies", ids["LoRaWAN"]).status_code == 201


def test_research_administrators_decide_on_completed_work_they_can_see(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    ids = terms(database)
    archivist_id = person(
        app_factory, "ari", "Ari Archivist", [{"role_code": "research_administrator"}]
    )
    assert archivist_id
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    entry = body(propose(owner, work_id, "research-areas", ids["Building energy"]))
    archivist = Actor(app_factory(), "ari")
    # Research administrators see only completed and archived work.
    assert decide(archivist, work_id, "research-areas", entry["id"], "VERIFY").status_code == 404
    assert propose(archivist, work_id, "technologies", ids["LoRaWAN"]).status_code == 404

    with database.begin() as connection:
        connection.execute(
            text("UPDATE research_works SET status = 'completed' WHERE id = :id"), {"id": work_id}
        )
    assert decide(archivist, work_id, "research-areas", entry["id"], "VERIFY").status_code == 200


def test_only_verified_classifications_reach_coverage_graph_exploration_and_publication(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    ids = terms(database)
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    verified_area = body(propose(owner, work_id, "research-areas", ids["Building energy"]))
    rejected_area = body(propose(owner, work_id, "research-areas", ids["Water quality"]))
    verified_technology = body(propose(owner, work_id, "technologies", ids["LoRaWAN"]))
    body(propose(owner, work_id, "technologies", ids["Zigbee"]))  # stays unverified
    for kind, entry, decision in (
        ("research-areas", verified_area, "VERIFY"),
        ("research-areas", rejected_area, "REJECT"),
        ("technologies", verified_technology, "VERIFY"),
    ):
        assert decide(coordinator, work_id, kind, entry["id"], decision).status_code == 200

    work = UUID(work_id)
    with database.connect() as connection:
        snapshot = authoritative_snapshot(connection, work)
        areas = _classifications(connection, (work,), association="area")
        technologies = _classifications(connection, (work,), association="technology")
        publication_options = verified_research_areas(connection, work)
    assert snapshot is not None
    assert {
        (item.relationship_type, str(item.end_pg_id))
        for item in snapshot.relationships
        if item.relationship_type in {"BELONGS_TO", "USES"}
    } == {("BELONGS_TO", ids["Building energy"]), ("USES", ids["LoRaWAN"])}
    assert {node.label for node in snapshot.nodes} >= {"ResearchArea", "Technology"}
    assert [item.name for item in areas[work]] == ["Building energy"]
    assert [item.name for item in technologies[work]] == ["LoRaWAN"]
    assert [area.name for area in publication_options] == ["Building energy"]
    # What a decision queued is exactly the verified graph.
    assert queued_digest(database, work_id) == snapshot.digest

    # Rebuild and reconcile agree, and area exploration shows the verified work only.
    graph = MemoryGraph()
    with database.begin() as connection:
        rebuild_graph(connection, graph, correlation_id=uuid4(), now=utc_now())
        assert reconcile_graph(connection, graph).in_sync is True
    viewer = Actor(app_factory(graph_store=graph), "researcher")
    explored = viewer.client.get(f"{API}/graph/research-areas/{ids['Building energy']}")
    assert explored.status_code == 200, explored.text
    assert [node["research_work_id"] for node in body(explored)["nodes"]] == [work_id]
    unverified = viewer.client.get(f"{API}/graph/research-areas/{ids['Water quality']}")
    # An area with no verified, visible work is not found, as for any hidden area.
    assert unverified.status_code == 404
