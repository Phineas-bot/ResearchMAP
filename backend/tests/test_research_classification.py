"""Researchers propose classifications (RM-096). Technologies are verified at once; the
assigned supervisor verifies or rejects research areas (RM-101)."""

import os
from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from api_support import API, body, csrf
from conftest import BACKEND_ROOT, AppFactory
from research_support import Actor, approved_work, grant, person, science
from sqlalchemy import Engine, select, text
from test_graph_projection import MemoryGraph

from app.governance_audit.public import audit_trail
from app.identity.public import utc_now
from app.organization.public import find_department_id
from app.research_knowledge.classification import decision_refusal
from app.research_knowledge.coverage import _classifications  # pyright: ignore[reportPrivateUsage]
from app.research_knowledge.graph_operations import rebuild_graph, reconcile_graph
from app.research_knowledge.graph_projection import authoritative_snapshot
from app.research_knowledge.public import verified_research_areas
from app.research_knowledge.tables import graph_projection_states
from app.research_lifecycle.public import WorkAccess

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


def assign(app_factory: AppFactory, work_id: str, role: str, user_id: UUID, revision: int) -> None:
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    assigned = coordinator.client.post(
        f"{API}/research-works/{work_id}/assignments",
        json={"role": role, "user_id": str(user_id), "team_revision": revision},
        headers=csrf(coordinator.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert assigned.status_code == 201, assigned.text


def supervised_work(app_factory: AppFactory, supervisor: UUID) -> str:
    work_id = approved_work(app_factory)
    assign(app_factory, work_id, "supervisor", supervisor, 0)
    return work_id


def test_technologies_are_verified_when_proposed_and_never_reviewed(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], supervisor: UUID
) -> None:
    ids = terms(database)
    work_id = supervised_work(app_factory, supervisor)
    owner = Actor(app_factory(), "researcher")
    sam = Actor(app_factory(), "sam")
    before = queued_digest(database, work_id)

    proposed = propose(owner, work_id, "technologies", ids["LoRaWAN"])
    assert proposed.status_code == 201, proposed.text
    technology = body(proposed)
    assert technology["state"] == "VERIFIED"
    assert technology["decided_by"]["display_name"] == "Rui Researcher"
    assert technology["decided_at"] is not None
    # It reaches the graph at once.
    with database.connect() as connection:
        snapshot = authoritative_snapshot(connection, UUID(work_id))
    assert snapshot is not None
    assert queued_digest(database, work_id) == snapshot.digest != before

    # Nobody decides, reverses or removes it.
    for decision in ("REJECT", "VERIFY"):
        refused = decide(sam, work_id, "technologies", technology["id"], decision)
        assert (refused.status_code, code(refused)) == (409, "technology_not_reviewed")
    removed = withdraw(owner, work_id, "technologies", technology["id"])
    assert (removed.status_code, code(removed)) == (409, "technology_not_reviewed")
    again = propose(owner, work_id, "technologies", ids["LoRaWAN"])
    assert (again.status_code, code(again)) == (409, "classification_exists")

    with database.connect() as connection:
        [record] = audit_trail(connection, resource_id=UUID(technology["id"]))
    assert record.action == "classification.proposed"
    assert record.details["state"] == "VERIFIED"


def test_a_technology_rejected_before_rm101_is_verified_when_proposed_again(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    ids = terms(database)
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    entry = body(propose(owner, work_id, "technologies", ids["Zigbee"]))
    with database.begin() as connection:
        connection.execute(
            text(
                "UPDATE research_work_technologies SET validation_state = 'REJECTED', "
                "validated_by = :by, validated_at = now(), decision_note = 'Not used' "
                "WHERE id = :id"
            ),
            {"by": people["coordinator"], "id": entry["id"]},
        )

    again = propose(owner, work_id, "technologies", ids["Zigbee"])

    assert again.status_code == 201, again.text
    assert body(again)["id"] == entry["id"]
    assert (body(again)["state"], body(again)["note"]) == ("VERIFIED", None)
    with database.connect() as connection:
        trail = audit_trail(connection, resource_id=UUID(entry["id"]))
    assert trail[-1].details["before"] == "REJECTED"


def test_the_assigned_supervisor_decides_research_areas_with_audit(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], supervisor: UUID
) -> None:
    ids = terms(database)
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")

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

    # Without a supervisor the proposal waits, and the work says why.
    assert body(classifications(owner, work_id))["awaiting_supervisor"] is True
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    waiting = decide(coordinator, work_id, "research-areas", area["id"], "VERIFY")
    assert (waiting.status_code, code(waiting)) == (403, "classification_decision_not_permitted")
    assert "none is assigned yet" in waiting.json()["error"]["message"]
    with database.connect() as connection:
        assert verified_research_areas(connection, UUID(work_id)) == ()

    assign(app_factory, work_id, "supervisor", supervisor, 0)
    sam = Actor(app_factory(), "sam")
    supervisor_view = body(classifications(sam, work_id))
    assert supervisor_view["awaiting_supervisor"] is False
    assert (supervisor_view["can_propose"], supervisor_view["can_decide"]) == (False, True)
    assert supervisor_view["options"] == {"research_areas": [], "technologies": []}
    before_decision = queued_digest(database, work_id)

    verified = decide(sam, work_id, "research-areas", area["id"], "VERIFY", "  Fits  ")
    assert verified.status_code == 200, verified.text
    assert body(verified)["state"] == "VERIFIED"
    assert body(verified)["decided_by"]["display_name"] == "Sam Supervisor"
    assert body(verified)["note"] == "Fits"
    assert queued_digest(database, work_id) != before_decision
    twice = decide(sam, work_id, "research-areas", area["id"], "VERIFY")
    assert (twice.status_code, code(twice)) == (409, "classification_already_decided")
    decided = withdraw(owner, work_id, "research-areas", area["id"])
    assert (decided.status_code, code(decided)) == (409, "classification_decided")

    # D1: a rejected area stays rejected unless the supervisor reconsiders it.
    water = body(propose(owner, work_id, "research-areas", ids["Water quality"]))
    assert body(decide(sam, work_id, "research-areas", water["id"], "REJECT"))["state"] == (
        "REJECTED"
    )
    reproposed = propose(owner, work_id, "research-areas", ids["Water quality"])
    assert (reproposed.status_code, code(reproposed)) == (409, "classification_rejected")
    reconsidered = decide(sam, work_id, "research-areas", water["id"], "VERIFY")
    assert body(reconsidered)["state"] == "VERIFIED"

    with database.connect() as connection:
        area_trail = audit_trail(connection, resource_id=UUID(area["id"]))
        water_trail = audit_trail(connection, resource_id=UUID(water["id"]))
    assert [record.action for record in area_trail] == [
        "classification.proposed",
        "classification.verified",
    ]
    assert area_trail[1].details["note"] == "Fits"
    assert area_trail[1].actor_role == "supervisor"
    assert [record.action for record in water_trail] == [
        "classification.proposed",
        "classification.rejected",
        "classification.verified",
    ]
    assert water_trail[2].details["before"] == "REJECTED"


def test_researchers_withdraw_an_undecided_research_area(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    ids = terms(database)
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    water = body(propose(owner, work_id, "research-areas", ids["Water quality"]))

    assert withdraw(owner, work_id, "research-areas", water["id"]).status_code == 204
    assert withdraw(owner, work_id, "research-areas", water["id"]).status_code == 404
    with database.connect() as connection:
        trail = audit_trail(connection, resource_id=UUID(water["id"]))
    assert [record.action for record in trail] == [
        "classification.proposed",
        "classification.withdrawn",
    ]


def test_renaming_a_verified_technology_reprojects_its_works(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    ids = terms(database)
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    assert propose(owner, work_id, "technologies", ids["LoRaWAN"]).status_code == 201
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
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], supervisor: UUID
) -> None:
    ids = terms(database)
    work_id = supervised_work(app_factory, supervisor)
    owner = Actor(app_factory(), "researcher")
    sam = Actor(app_factory(), "sam")
    first = body(propose(owner, work_id, "research-areas", ids["Building energy"]))
    second = body(propose(owner, work_id, "research-areas", ids["Water quality"]))
    with database.begin() as connection:
        connection.execute(text("UPDATE research_areas SET active = false"))

    refused = decide(sam, work_id, "research-areas", first["id"], "VERIFY")
    assert (refused.status_code, code(refused)) == (422, "term_inactive")
    assert decide(sam, work_id, "research-areas", second["id"], "REJECT").status_code == 200


def test_who_may_propose_decide_or_only_read(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], supervisor: UUID
) -> None:
    ids = terms(database)
    grant(
        app_factory, people["mathematician"], "faculty_administrator", faculty_id=science(database)
    )
    with database.connect() as connection:
        cs = find_department_id(connection, science(database), "CS")
    examiner = person(
        app_factory, "eve", "Eve Examiner", [{"role_code": "supervisor", "department_id": str(cs)}]
    )
    work_id = supervised_work(app_factory, supervisor)
    assign(app_factory, work_id, "examiner", examiner, 1)
    owner = Actor(app_factory(), "researcher")
    entry = body(propose(owner, work_id, "research-areas", ids["Building energy"]))
    other = body(propose(owner, work_id, "research-areas", ids["Water quality"]))

    # The owner proposes but doesn't decide.
    own = decide(owner, work_id, "research-areas", entry["id"], "VERIFY")
    assert (own.status_code, code(own)) == (403, "classification_decision_not_permitted")
    # The work's examiner, its coordinator and the faculty's Dean see it but decide nothing,
    # and none of them proposes.
    eve = Actor(app_factory(), "eve")
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator")
    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")
    for actor in (eve, coordinator, dean):
        view = body(classifications(actor, work_id))
        assert (view["can_propose"], view["can_decide"]) == (False, False)
        refused = decide(actor, work_id, "research-areas", entry["id"], "VERIFY")
        assert (refused.status_code, code(refused)) == (
            403,
            "classification_decision_not_permitted",
        )
        proposal = propose(actor, work_id, "technologies", ids["LoRaWAN"])
        assert (proposal.status_code, code(proposal)) == (
            403,
            "classification_proposal_not_permitted",
        )

    # Another department's researcher, an unassigned supervisor and the system
    # administrator can't see the work.
    person(
        app_factory, "rex", "Rex Reviewer", [{"role_code": "supervisor", "department_id": str(cs)}]
    )
    outsider = Actor(app_factory(), "mathematician").act_as("researcher")
    unassigned = Actor(app_factory(), "rex")
    admin = Actor(app_factory(), "admin")
    for actor in (outsider, unassigned, admin):
        assert classifications(actor, work_id).status_code == 404
        assert propose(actor, work_id, "technologies", ids["LoRaWAN"]).status_code == 404
        assert decide(actor, work_id, "research-areas", entry["id"], "VERIFY").status_code == 404
    # The public must sign in.
    anonymous = app_factory()
    assert anonymous.get(f"{API}/research-works/{work_id}/classifications").status_code == 401

    # The assigned supervisor decides.
    sam = Actor(app_factory(), "sam")
    assert decide(sam, work_id, "research-areas", entry["id"], "VERIFY").status_code == 200
    # An entry of another work is not found through this one.
    elsewhere = supervised_work(app_factory, supervisor)
    assert decide(sam, elsewhere, "research-areas", other["id"], "VERIFY").status_code == 404


def test_research_administrators_read_completed_work_but_decide_nothing(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    ids = terms(database)
    person(app_factory, "ari", "Ari Archivist", [{"role_code": "research_administrator"}])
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
    assert classifications(archivist, work_id).status_code == 200
    refused = decide(archivist, work_id, "research-areas", entry["id"], "VERIFY")
    assert (refused.status_code, code(refused)) == (403, "classification_decision_not_permitted")


def test_a_supervisor_who_takes_part_in_the_work_decides_nothing() -> None:
    # Team rules keep a work's supervisor off its research team; the rule holds regardless.
    access = WorkAccess(
        research_work_id=uuid4(),
        owner_user_id=uuid4(),
        department_id=uuid4(),
        faculty_id=uuid4(),
        research_type="BSC_PROJECT",
        status="active",
        audience="supervisor",
        participates=True,
        positions=frozenset({"supervisor"}),
        has_supervisor=True,
    )
    refused = decision_refusal(access, "research-areas")
    assert refused is not None and refused.code == "classification_self_decision_forbidden"
    # Technologies are never decided, even by the supervisor.
    technology = decision_refusal(access, "technologies")
    assert technology is not None and technology.code == "technology_not_reviewed"


def test_only_verified_classifications_reach_coverage_graph_exploration_and_publication(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], supervisor: UUID
) -> None:
    ids = terms(database)
    work_id = supervised_work(app_factory, supervisor)
    owner = Actor(app_factory(), "researcher")
    sam = Actor(app_factory(), "sam")
    verified_area = body(propose(owner, work_id, "research-areas", ids["Building energy"]))
    rejected_area = body(propose(owner, work_id, "research-areas", ids["Water quality"]))
    for name in ("LoRaWAN", "Zigbee"):
        assert propose(owner, work_id, "technologies", ids[name]).status_code == 201
    for entry, decision in ((verified_area, "VERIFY"), (rejected_area, "REJECT")):
        assert decide(sam, work_id, "research-areas", entry["id"], decision).status_code == 200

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
    } == {
        ("BELONGS_TO", ids["Building energy"]),
        ("USES", ids["LoRaWAN"]),
        ("USES", ids["Zigbee"]),
    }
    assert {node.label for node in snapshot.nodes} >= {"ResearchArea", "Technology"}
    assert [item.name for item in areas[work]] == ["Building energy"]
    assert [item.name for item in technologies[work]] == ["LoRaWAN", "Zigbee"]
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


# --- Migration ------------------------------------------------------------------------

BEFORE = "20261024_0033"


@pytest.fixture
def migrations() -> Iterator[Config]:
    """Alembic for this test database, returned to head even when the test fails."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", os.environ["TEST_DATABASE_URL"].replace("%", "%%"))
    yield config
    command.upgrade(config, "head")


def _technology(database: Engine, entry_id: str) -> Any:
    with database.connect() as connection:
        return (
            connection.execute(
                text(
                    "SELECT validation_state, validated_by, validated_at "
                    "FROM research_work_technologies WHERE id = :id"
                ),
                {"id": entry_id},
            )
            .mappings()
            .one()
        )


def technology_names(connection: Any, work_id: str) -> list[str]:
    """The work's technologies as coverage counts them: verified ones only."""
    work = UUID(work_id)
    return [
        item.name
        for item in _classifications(connection, (work,), association="technology").get(work, ())
    ]


def test_migration_verifies_waiting_technologies_and_reverses(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID], migrations: Config
) -> None:
    ids = terms(database)
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    waiting = body(propose(owner, work_id, "technologies", ids["LoRaWAN"]))
    rejected = body(propose(owner, work_id, "technologies", ids["Zigbee"]))
    command.downgrade(migrations, BEFORE)
    with database.begin() as connection:
        # As the earlier rules left them: one waiting, one rejected by a coordinator.
        connection.execute(
            text(
                "UPDATE research_work_technologies SET validation_state = 'UNVERIFIED', "
                "validated_by = NULL, validated_at = NULL WHERE id = :id"
            ),
            {"id": waiting["id"]},
        )
        connection.execute(
            text(
                "UPDATE research_work_technologies SET validation_state = 'REJECTED', "
                "validated_by = :by, validated_at = :at WHERE id = :id"
            ),
            {
                "by": people["coordinator"],
                "at": utc_now() - timedelta(days=1),
                "id": rejected["id"],
            },
        )
        # An entry no person proposed, from another source: it must not be verified.
        suggested = str(uuid4())
        bluetooth = str(uuid4())
        connection.execute(
            text(
                "INSERT INTO technologies (id, code, name, active, created_at) "
                "VALUES (:id, 'BLUETOOTH', 'Bluetooth', true, now())"
            ),
            {"id": bluetooth},
        )
        connection.execute(
            text(
                "INSERT INTO research_work_technologies (id, research_work_id, technology_id, "
                "source_type, source_record_id, validation_state, created_at) VALUES "
                "(:id, :work, :term, 'METADATA_SUGGESTION', :work, 'UNVERIFIED', now())"
            ),
            {"id": suggested, "work": work_id, "term": bluetooth},
        )

    command.upgrade(migrations, "head")

    verified = _technology(database, waiting["id"])
    assert (verified["validation_state"], verified["validated_by"]) == (
        "VERIFIED",
        people["researcher"],
    )
    assert _technology(database, rejected["id"])["validation_state"] == "REJECTED"
    with database.connect() as connection:
        [record] = [
            item
            for item in audit_trail(connection, resource_id=UUID(waiting["id"]))
            if item.details.get("change") == "RM-101"
        ]
        jobs = connection.execute(
            text(
                "SELECT count(*) FROM background_jobs "
                "WHERE idempotency_key = 'graph:catch-up:rm-101-technologies'"
            )
        ).scalar_one()
    assert (record.action, record.actor_user_id) == ("classification.verified", None)
    assert jobs == 1
    left = _technology(database, suggested)
    assert (left["validation_state"], left["validated_by"]) == ("UNVERIFIED", None)
    with database.connect() as connection:
        assert technology_names(connection, work_id) == ["LoRaWAN"]

    # A researcher who proposes it makes it theirs, verified; its source stays recorded.
    proposed = propose(owner, work_id, "technologies", bluetooth)
    assert proposed.status_code == 201, proposed.text
    assert body(proposed)["id"] == suggested
    assert (body(proposed)["state"], body(proposed)["source_type"]) == (
        "VERIFIED",
        "METADATA_SUGGESTION",
    )
    assert body(proposed)["proposed_by"]["display_name"] == "Rui Researcher"

    command.downgrade(migrations, BEFORE)
    restored = _technology(database, waiting["id"])
    assert (restored["validation_state"], restored["validated_by"]) == ("UNVERIFIED", None)
    assert _technology(database, rejected["id"])["validation_state"] == "REJECTED"
