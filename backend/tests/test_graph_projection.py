"""Verified Neo4j projection behavior (RM-051)."""

import importlib.util
import os
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from api_support import API, body, csrf
from conftest import AppFactory
from research_support import Actor, approved_work
from sqlalchemy import Engine, func, select

from app.research_knowledge.graph import (
    GRAPH_SCHEMA_VERSION,
    GraphNode,
    GraphRelationship,
    GraphSnapshot,
    reconcile,
)
from app.research_knowledge.graph_adapter import (
    GraphAdapterUnavailable,
    ManagedGraphInventory,
    Neo4jGraphAdapter,
)
from app.research_knowledge.graph_cli import rebuild_authorized
from app.research_knowledge.graph_jobs import graph_job_handlers, graph_outbox_handlers
from app.research_knowledge.graph_operations import (
    projection_status,
    rebuild_graph,
    reconcile_graph,
)
from app.research_knowledge.graph_projection import authoritative_snapshot
from app.research_knowledge.graph_state import (
    GRAPH_CATCH_UP_JOB,
    graph_catch_up_key,
    queue_graph_projection,
)
from app.research_knowledge.tables import graph_projection_states
from app.system.work import (
    background_jobs,
    enqueue_job,
    relay_outbox,
    run_next_job,
    utc_now,
)

WORK_ID = UUID("10000000-0000-0000-0000-000000000001")
OWNER_ID = UUID("20000000-0000-0000-0000-000000000001")
OUTPUT_ID = UUID("30000000-0000-0000-0000-000000000001")
AREA_ID = UUID("40000000-0000-0000-0000-000000000001")
TECHNOLOGY_ID = UUID("50000000-0000-0000-0000-000000000001")


class Clock:
    def __init__(self) -> None:
        self.current = utc_now()

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **delta: float) -> None:
        self.current += timedelta(**delta)


class MemoryGraph:
    def __init__(self, *, failures: int = 0) -> None:
        self.failures = failures
        self.calls = 0
        self.snapshots: dict[UUID, GraphSnapshot] = {}

    def project(self, snapshot: GraphSnapshot) -> None:
        self.calls += 1
        if self.calls <= self.failures:
            raise GraphAdapterUnavailable
        self.snapshots[snapshot.work_id] = snapshot

    def read_work(self, work_id: UUID) -> GraphSnapshot:
        return self.snapshots.get(
            work_id, GraphSnapshot.build(work_id=work_id, nodes=(), relationships=())
        )

    def work_ids(self) -> tuple[UUID, ...]:
        return tuple(sorted(self.snapshots))

    def inventory(self) -> ManagedGraphInventory:
        return ManagedGraphInventory(
            tuple(sorted({node.key for item in self.snapshots.values() for node in item.nodes})),
            tuple(
                sorted(
                    {
                        relationship.key
                        for item in self.snapshots.values()
                        for relationship in item.relationships
                    }
                )
            ),
        )

    def authorized_relationships(
        self,
        allowed_work_ids: Sequence[UUID],
        relationship_types: Sequence[str],
        *,
        source_work_id: UUID | None = None,
        area_id: UUID | None = None,
    ) -> tuple[GraphRelationship, ...]:
        allowed = set(allowed_work_ids)
        requested = set(relationship_types)
        relationships = {
            relationship.key: relationship
            for snapshot in self.snapshots.values()
            for relationship in snapshot.relationships
            if relationship.relationship_type in requested
            and (
                (
                    relationship.relationship_type == "BELONGS_TO"
                    and relationship.start_pg_id in allowed
                    and (area_id is None or relationship.end_pg_id == area_id)
                )
                or (
                    relationship.relationship_type != "BELONGS_TO"
                    and relationship.start_pg_id in allowed
                    and relationship.end_pg_id in allowed
                    and (
                        source_work_id is None
                        or source_work_id in (relationship.start_pg_id, relationship.end_pg_id)
                    )
                )
            )
        }
        return tuple(relationships[key] for key in sorted(relationships))

    def replace_all(self, snapshots: Sequence[GraphSnapshot]) -> None:
        self.snapshots = {item.work_id: item for item in snapshots}

    def close(self) -> None:
        pass


def snapshot(*, title: str = "Verified research", classified: bool = False) -> GraphSnapshot:
    """A work's verified graph; `classified` adds a verified area and technology (RM-096)."""
    classification_nodes = (
        (
            GraphNode("ResearchArea", AREA_ID, {"code": "ENERGY", "name": "Energy"}),
            GraphNode("Technology", TECHNOLOGY_ID, {"code": "LORAWAN", "name": "LoRaWAN"}),
        )
        if classified
        else ()
    )
    classification_relationships = (
        (
            GraphRelationship(
                "BELONGS_TO",
                "ResearchWork",
                WORK_ID,
                "ResearchArea",
                AREA_ID,
                {"basis": "VERIFIED"},
            ),
            GraphRelationship(
                "USES", "ResearchWork", WORK_ID, "Technology", TECHNOLOGY_ID, {"basis": "VERIFIED"}
            ),
        )
        if classified
        else ()
    )
    return GraphSnapshot.build(
        work_id=WORK_ID,
        nodes=(
            GraphNode("ResearchOutput", OUTPUT_ID, {"output_type": "dataset"}),
            GraphNode(
                "ResearchWork",
                WORK_ID,
                {"title": title, "research_type": "BSC_PROJECT", "status": "active"},
            ),
            GraphNode("Researcher", OWNER_ID, {}),
            *classification_nodes,
        ),
        relationships=(
            GraphRelationship("PRODUCED", "ResearchWork", WORK_ID, "ResearchOutput", OUTPUT_ID, {}),
            *classification_relationships,
            GraphRelationship(
                "CONTRIBUTED_TO",
                "Researcher",
                OWNER_ID,
                "ResearchWork",
                WORK_ID,
                {"role": "owner"},
            ),
        ),
    )


def test_snapshot_digest_is_stable_across_input_order() -> None:
    expected = snapshot()

    reordered = GraphSnapshot.build(
        work_id=WORK_ID,
        nodes=tuple(reversed(expected.nodes)),
        relationships=tuple(reversed(expected.relationships)),
    )

    assert reordered == expected
    assert reordered.digest == expected.digest


def test_production_rebuild_needs_confirmation_and_separate_authorization() -> None:
    assert rebuild_authorized("development", confirm=True, production_authorization=None)
    assert not rebuild_authorized("production", confirm=True, production_authorization=None)
    assert not rebuild_authorized(
        "production",
        confirm=False,
        production_authorization="RM-051-PRODUCTION-DERIVED-REBUILD",
    )
    assert rebuild_authorized(
        "production",
        confirm=True,
        production_authorization="RM-051-PRODUCTION-DERIVED-REBUILD",
    )


def test_reconciliation_reports_missing_extra_and_divergent_elements() -> None:
    expected = snapshot()
    actual = GraphSnapshot.build(
        work_id=WORK_ID,
        nodes=(
            GraphNode(
                "ResearchWork",
                WORK_ID,
                {"title": "Stale title", "research_type": "BSC_PROJECT", "status": "active"},
            ),
            GraphNode("Researcher", OWNER_ID, {}),
            GraphNode("Researcher", UUID("20000000-0000-0000-0000-000000000099"), {}),
        ),
        relationships=(expected.relationships[0],),
    )

    report = reconcile(expected, actual)

    assert [(item.label, item.pg_id) for item in report.missing_nodes] == [
        ("ResearchOutput", OUTPUT_ID)
    ]
    assert len(report.extra_nodes) == 1
    assert [(item.label, item.pg_id) for item in report.divergent_nodes] == [
        ("ResearchWork", WORK_ID)
    ]
    assert report.missing_relationships == (expected.relationships[1],)
    assert report.extra_relationships == ()
    assert report.in_sync is False


@pytest.mark.postgres
def test_authoritative_snapshot_contains_only_current_verified_facts(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = approved_work(app_factory)
    owner = Actor(app_factory(), "researcher")
    created = owner.client.post(
        f"{API}/research-works/{work_id}/outputs",
        json={"output_type": "DATASET", "title": "Verified sensor readings"},
        headers=csrf(owner.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert created.status_code == 201, created.text

    with database.connect() as connection:
        projected = authoritative_snapshot(connection, UUID(work_id))

    assert projected is not None
    assert [(node.label, node.pg_id) for node in projected.nodes] == [
        ("ResearchOutput", UUID(body(created)["id"])),
        ("ResearchWork", UUID(work_id)),
        ("Researcher", people["researcher"]),
    ]
    assert [relationship.relationship_type for relationship in projected.relationships] == [
        "CONTRIBUTED_TO",
        "PRODUCED",
    ]
    contribution = projected.relationships[0]
    assert contribution.properties["role"] == "lead"
    assert all("description" not in node.properties for node in projected.nodes)


@pytest.mark.postgres
def test_duplicate_projection_requests_converge_and_interrupted_job_retries(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = UUID(approved_work(app_factory))
    relay_outbox(database, graph_outbox_handlers(), batch_size=200)
    clock = Clock()
    with database.begin() as connection:
        duplicate = queue_graph_projection(
            connection, work_id, correlation_id=uuid4(), now=clock.current
        )
    assert duplicate is None

    graph = MemoryGraph(failures=1)
    handlers = graph_job_handlers(graph)
    assert (
        run_next_job(database, handlers, worker_id="graph-test", lease_seconds=30, now=clock)
        == "queued"
    )
    clock.advance(seconds=5)
    assert (
        run_next_job(database, handlers, worker_id="graph-test", lease_seconds=30, now=clock)
        == "succeeded"
    )

    with database.connect() as connection:
        state = (
            connection.execute(
                select(graph_projection_states).where(
                    graph_projection_states.c.research_work_id == work_id
                )
            )
            .mappings()
            .one()
        )
        job_count = connection.execute(
            select(func.count())
            .select_from(background_jobs)
            .where(background_jobs.c.kind == "project_verified_graph")
        ).scalar_one()
        after_sync = queue_graph_projection(
            connection, work_id, correlation_id=uuid4(), now=clock.current
        )

    assert graph.calls == 2
    assert graph.snapshots[work_id].digest == state["desired_digest"]
    assert state["projected_digest"] == state["desired_digest"]
    assert state["status"] == "SYNCED"
    assert state["attempts"] == 2
    assert state["failure_code"] is None
    assert job_count == 1
    assert after_sync is None


@pytest.mark.postgres
def test_final_provider_failure_is_sanitized_and_exposed_as_lag(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = UUID(approved_work(app_factory))
    now = utc_now()
    with database.begin() as connection:
        job_id = queue_graph_projection(connection, work_id, correlation_id=uuid4(), now=now)
        assert job_id is not None
        connection.execute(
            background_jobs.update().where(background_jobs.c.id == job_id).values(max_attempts=1)
        )

    result = run_next_job(
        database,
        graph_job_handlers(MemoryGraph(failures=1)),
        worker_id="graph-test",
        lease_seconds=30,
    )

    with database.connect() as connection:
        [state] = projection_status(connection)
        job = (
            connection.execute(select(background_jobs).where(background_jobs.c.id == job_id))
            .mappings()
            .one()
        )
    assert result == "succeeded"
    assert state.research_work_id == work_id
    assert state.status == "FAILED"
    assert state.lagged is True
    assert state.failure_code == "graph_unavailable"
    assert job["last_error"] is None


@pytest.mark.postgres
def test_rebuild_is_deterministic_and_reconciliation_reports_global_drift(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work_id = UUID(approved_work(app_factory))
    graph = MemoryGraph()
    now = utc_now()

    with database.begin() as connection:
        first = rebuild_graph(connection, graph, correlation_id=uuid4(), now=now)
    first_digest = graph.snapshots[work_id].digest
    with database.begin() as connection:
        second = rebuild_graph(connection, graph, correlation_id=uuid4(), now=now)
        in_sync = reconcile_graph(connection, graph)

    assert first == second == (first_digest,)
    assert in_sync.in_sync is True

    current = graph.snapshots[work_id]
    changed_nodes: list[GraphNode] = []
    for node in current.nodes:
        properties = dict(node.properties)
        if node.label == "ResearchWork":
            properties["title"] = "stale"
        changed_nodes.append(GraphNode(node.label, node.pg_id, properties))
    graph.snapshots[work_id] = GraphSnapshot.build(
        work_id=work_id,
        nodes=tuple(changed_nodes),
        relationships=current.relationships,
    )
    graph.snapshots[WORK_ID] = snapshot()
    with database.connect() as connection:
        drift = reconcile_graph(connection, graph)

    assert drift.in_sync is False
    assert drift.extra_work_ids == (WORK_ID,)
    assert ("ResearchWork", str(WORK_ID)) in drift.extra_node_keys
    assert drift.extra_relationship_keys
    [work_report] = drift.work_reports
    assert [(item.label, item.pg_id) for item in work_report.divergent_nodes] == [
        ("ResearchWork", work_id)
    ]


def _catch_up_migration():
    path = (
        Path(__file__).resolve().parents[1]
        / "migrations/versions/20261022_0031_rm096_graph_catch_up.py"
    )
    spec = importlib.util.spec_from_file_location("rm096_graph_catch_up", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_projection_version_change_requeues_every_out_of_date_work(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """RM-096: a checkpoint left SYNCED on an earlier version is caught up, once."""
    # The migration queues exactly the job the worker handles, for this version.
    migration = _catch_up_migration()
    assert migration.KIND == GRAPH_CATCH_UP_JOB
    assert graph_catch_up_key(GRAPH_SCHEMA_VERSION) == migration.KEY

    # Projected before the upgrade, under the earlier projection version.
    monkeypatch.setattr("app.research_knowledge.graph.GRAPH_SCHEMA_VERSION", "rm-052-v1")
    work_id = UUID(approved_work(app_factory))
    relay_outbox(database, graph_outbox_handlers(), batch_size=200)
    graph = MemoryGraph()
    handlers = graph_job_handlers(graph)
    while run_next_job(database, handlers, worker_id="graph-test", lease_seconds=30):
        pass
    earlier = graph.snapshots[work_id].digest
    monkeypatch.undo()
    with database.begin() as connection:
        queued = enqueue_job(
            connection,
            kind=GRAPH_CATCH_UP_JOB,
            payload={"projection_version": GRAPH_SCHEMA_VERSION},
            idempotency_key=graph_catch_up_key(GRAPH_SCHEMA_VERSION),
            correlation_id=uuid4(),
            now=utc_now(),
        )
        again = enqueue_job(
            connection,
            kind=GRAPH_CATCH_UP_JOB,
            payload={},
            idempotency_key=graph_catch_up_key(GRAPH_SCHEMA_VERSION),
            correlation_id=uuid4(),
            now=utc_now(),
        )
    assert queued is not None and again is None

    while run_next_job(database, handlers, worker_id="graph-test", lease_seconds=30):
        pass

    with database.connect() as connection:
        snapshot = authoritative_snapshot(connection, work_id)
        state = (
            connection.execute(
                select(graph_projection_states).where(
                    graph_projection_states.c.research_work_id == work_id
                )
            )
            .mappings()
            .one()
        )
    assert snapshot is not None
    assert snapshot.digest != earlier
    assert (state["status"], state["projected_digest"]) == ("SYNCED", snapshot.digest)
    assert graph.snapshots[work_id].digest == snapshot.digest


@pytest.mark.postgres
def test_real_neo4j_adapter_is_idempotent_and_removes_stale_managed_elements() -> None:
    uri = os.getenv("NEO4J_TEST_URI")
    if not uri:
        pytest.skip("NEO4J_TEST_URI is not set")
    graph = Neo4jGraphAdapter(
        uri,
        os.getenv("NEO4J_TEST_USER", "neo4j"),
        os.getenv("NEO4J_TEST_PASSWORD", "researchmap-local-only"),
    )
    expected = snapshot(classified=True)
    changed = GraphSnapshot.build(
        work_id=WORK_ID,
        nodes=tuple(node for node in expected.nodes if node.label != "ResearchOutput"),
        relationships=tuple(
            relationship
            for relationship in expected.relationships
            if relationship.relationship_type != "PRODUCED"
        ),
    )
    try:
        graph.replace_all(())
        graph.project(expected)
        graph.project(expected)
        assert graph.read_work(WORK_ID) == expected
        assert graph.work_ids() == (WORK_ID,)

        graph.project(changed)
        assert graph.read_work(WORK_ID) == changed
    finally:
        graph.replace_all(())
        graph.close()
