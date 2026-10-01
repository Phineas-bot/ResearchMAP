"""Authorization-first related-work, lineage, and area exploration (RM-052)."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from api_support import API, body
from conftest import AppFactory
from research_support import Actor, approved_work, department_of, grant
from sqlalchemy import Engine
from test_graph_projection import MemoryGraph

from app.research_knowledge.graph_projection import authoritative_snapshots
from app.research_knowledge.tables import (
    research_areas,
    research_relationships,
    research_work_areas,
)

pytestmark = pytest.mark.postgres


def _verified_graph_facts(
    database: Engine,
    *,
    source_work_id: UUID,
    visible_work_id: UUID,
    hidden_work_id: UUID,
    validator_id: UUID,
) -> UUID:
    now = datetime(2026, 10, 1, 12, tzinfo=UTC)
    area_id = uuid4()
    with database.begin() as connection:
        connection.execute(
            research_areas.insert().values(
                id=area_id,
                code="SUSTAINABLE-CAMPUS",
                name="Sustainable campus systems",
                active=True,
                created_at=now,
            )
        )
        for work_id in (source_work_id, visible_work_id, hidden_work_id):
            connection.execute(
                research_work_areas.insert().values(
                    id=uuid4(),
                    research_work_id=work_id,
                    research_area_id=area_id,
                    source_type="MANUAL_VALIDATION",
                    source_record_id=work_id,
                    validation_state="VERIFIED",
                    validated_by=validator_id,
                    validated_at=now,
                    created_at=now,
                )
            )
        connection.execute(
            research_relationships.insert(),
            [
                {
                    "id": uuid4(),
                    "source_work_id": source_work_id,
                    "target_work_id": visible_work_id,
                    "relationship_type": "EXTENDS",
                    "basis": "DECLARED_CONTINUATION",
                    "source_type": "MANUAL_VALIDATION",
                    "source_record_id": visible_work_id,
                    "confidence": None,
                    "validation_state": "VERIFIED",
                    "validated_by": validator_id,
                    "validated_at": now,
                    "created_at": now,
                },
                {
                    "id": uuid4(),
                    "source_work_id": source_work_id,
                    "target_work_id": hidden_work_id,
                    "relationship_type": "INSPIRED_BY",
                    "basis": "EXPLICIT_CITATION",
                    "source_type": "MANUAL_VALIDATION",
                    "source_record_id": hidden_work_id,
                    "confidence": 1.0,
                    "validation_state": "VERIFIED",
                    "validated_by": validator_id,
                    "validated_at": now,
                    "created_at": now,
                },
            ],
        )
    return area_id


def test_hidden_graph_facts_leave_no_nodes_edges_counts_or_navigation(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
) -> None:
    assert people
    source = UUID(approved_work(app_factory, owner="researcher", department="CS"))
    visible = UUID(approved_work(app_factory, owner="researcher", department="CS"))
    mathematician = Actor(app_factory(), "mathematician")
    grant(
        app_factory,
        people["coordinator"],
        "department_coordinator",
        department_id=department_of(mathematician),
    )
    hidden = UUID(approved_work(app_factory, owner="mathematician", department="MATH"))
    area_id = _verified_graph_facts(
        database,
        source_work_id=source,
        visible_work_id=visible,
        hidden_work_id=hidden,
        validator_id=people["coordinator"],
    )
    graph = MemoryGraph()
    with database.connect() as connection:
        graph.replace_all(authoritative_snapshots(connection))

    viewer = Actor(app_factory(graph_store=graph), "researcher")

    lineage_response = viewer.client.get(f"{API}/research-works/{source}/lineage")
    assert lineage_response.status_code == 200, lineage_response.text
    lineage = body(lineage_response)
    assert lineage["total"] == 1
    assert lineage["edges"][0]["relationship_type"] == "EXTENDS"
    assert lineage["edges"][0]["provenance"]["validation_state"] == "VERIFIED"
    assert str(visible) in lineage_response.text
    assert str(hidden) not in lineage_response.text
    assert "file" not in lineage_response.text.lower()

    area_response = viewer.client.get(f"{API}/graph/research-areas/{area_id}")
    assert area_response.status_code == 200, area_response.text
    area = body(area_response)
    assert area["total"] == 2
    assert {item["research_work_id"] for item in area["nodes"]} == {
        str(source),
        str(visible),
    }
    assert str(hidden) not in area_response.text

    hidden_response = viewer.client.get(f"{API}/research-works/{hidden}/lineage")
    assert hidden_response.status_code == 404
    assert str(hidden) not in hidden_response.text


def test_recorded_related_work_uses_only_visible_verified_edges(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
) -> None:
    assert people
    source = UUID(approved_work(app_factory, owner="researcher", department="CS"))
    visible = UUID(approved_work(app_factory, owner="researcher", department="CS"))
    mathematician = Actor(app_factory(), "mathematician")
    grant(
        app_factory,
        people["coordinator"],
        "department_coordinator",
        department_id=department_of(mathematician),
    )
    hidden = UUID(approved_work(app_factory, owner="mathematician", department="MATH"))
    now = datetime(2026, 10, 1, 12, tzinfo=UTC)
    with database.begin() as connection:
        for target, confidence in ((visible, 0.7), (hidden, 0.99)):
            connection.execute(
                research_relationships.insert().values(
                    id=uuid4(),
                    source_work_id=source,
                    target_work_id=target,
                    relationship_type="RELATED_TO",
                    basis="REVIEWER_CONFIRMED_SIMILARITY",
                    source_type="MANUAL_VALIDATION",
                    source_record_id=target,
                    confidence=confidence,
                    validation_state="VERIFIED",
                    validated_by=people["coordinator"],
                    validated_at=now,
                    created_at=now,
                )
            )
    graph = MemoryGraph()
    with database.connect() as connection:
        graph.replace_all(authoritative_snapshots(connection))
    viewer = Actor(app_factory(graph_store=graph), "researcher")

    response = viewer.client.get(f"{API}/research-works/{source}/related")

    assert response.status_code == 200, response.text
    page = body(response)
    assert page["total"] == 1
    assert page["items"][0]["research_work_id"] == str(visible)
    assert page["items"][0]["relationship"]["kind"] == "RECORDED"
    assert page["items"][0]["relationship"]["provenance"]["validation_state"] == "VERIFIED"
    assert str(hidden) not in response.text
