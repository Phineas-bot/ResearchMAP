"""Replaceable Neo4j adapter for the verified ResearchMAP graph."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import LiteralString, Protocol
from uuid import UUID

from neo4j import Driver, GraphDatabase, ManagedTransaction

from app.research_knowledge.graph import (
    GRAPH_SCHEMA_VERSION,
    NODE_LABELS,
    RELATIONSHIP_TYPES,
    GraphNode,
    GraphRelationship,
    GraphSnapshot,
)

_NODE_MERGE_QUERIES: dict[str, LiteralString] = {
    "ResearchWork": "MERGE (n:ResearchMAPProjection:ResearchWork "
    "{kind: $kind, pg_id: $pg_id}) SET n = $properties",
    "Researcher": "MERGE (n:ResearchMAPProjection:Researcher "
    "{kind: $kind, pg_id: $pg_id}) SET n = $properties",
    "ResearchOutput": "MERGE (n:ResearchMAPProjection:ResearchOutput "
    "{kind: $kind, pg_id: $pg_id}) SET n = $properties",
    "ResearchArea": "MERGE (n:ResearchMAPProjection:ResearchArea "
    "{kind: $kind, pg_id: $pg_id}) SET n = $properties",
    "Technology": "MERGE (n:ResearchMAPProjection:Technology "
    "{kind: $kind, pg_id: $pg_id}) SET n = $properties",
}
_RELATIONSHIP_MERGE_QUERIES: dict[str, LiteralString] = {
    "CONTRIBUTED_TO": "MATCH (a:ResearchMAPProjection {kind: $start_kind, pg_id: $start_id}) "
    "MATCH (b:ResearchMAPProjection {kind: $end_kind, pg_id: $end_id}) "
    "MERGE (a)-[r:CONTRIBUTED_TO {research_work_id: $work_id}]->(b) SET r = $properties",
    "SUPERVISED": "MATCH (a:ResearchMAPProjection {kind: $start_kind, pg_id: $start_id}) "
    "MATCH (b:ResearchMAPProjection {kind: $end_kind, pg_id: $end_id}) "
    "MERGE (a)-[r:SUPERVISED {research_work_id: $work_id}]->(b) SET r = $properties",
    "REVIEWED": "MATCH (a:ResearchMAPProjection {kind: $start_kind, pg_id: $start_id}) "
    "MATCH (b:ResearchMAPProjection {kind: $end_kind, pg_id: $end_id}) "
    "MERGE (a)-[r:REVIEWED {research_work_id: $work_id}]->(b) SET r = $properties",
    "PRODUCED": "MATCH (a:ResearchMAPProjection {kind: $start_kind, pg_id: $start_id}) "
    "MATCH (b:ResearchMAPProjection {kind: $end_kind, pg_id: $end_id}) "
    "MERGE (a)-[r:PRODUCED {research_work_id: $work_id}]->(b) SET r = $properties",
    "BELONGS_TO": "MATCH (a:ResearchMAPProjection {kind: $start_kind, pg_id: $start_id}) "
    "MATCH (b:ResearchMAPProjection {kind: $end_kind, pg_id: $end_id}) "
    "MERGE (a)-[r:BELONGS_TO {research_work_id: $work_id}]->(b) SET r = $properties",
    "USES": "MATCH (a:ResearchMAPProjection {kind: $start_kind, pg_id: $start_id}) "
    "MATCH (b:ResearchMAPProjection {kind: $end_kind, pg_id: $end_id}) "
    "MERGE (a)-[r:USES {research_work_id: $work_id}]->(b) SET r = $properties",
    "RELATED_TO": "MATCH (a:ResearchMAPProjection {kind: $start_kind, pg_id: $start_id}) "
    "MATCH (b:ResearchMAPProjection {kind: $end_kind, pg_id: $end_id}) "
    "MERGE (a)-[r:RELATED_TO {research_work_id: $work_id}]->(b) SET r = $properties",
    "EXTENDS": "MATCH (a:ResearchMAPProjection {kind: $start_kind, pg_id: $start_id}) "
    "MATCH (b:ResearchMAPProjection {kind: $end_kind, pg_id: $end_id}) "
    "MERGE (a)-[r:EXTENDS {research_work_id: $work_id}]->(b) SET r = $properties",
    "INSPIRED_BY": "MATCH (a:ResearchMAPProjection {kind: $start_kind, pg_id: $start_id}) "
    "MATCH (b:ResearchMAPProjection {kind: $end_kind, pg_id: $end_id}) "
    "MERGE (a)-[r:INSPIRED_BY {research_work_id: $work_id}]->(b) SET r = $properties",
}


class GraphAdapterUnavailable(Exception):
    """A sanitized retryable provider failure; the driver detail is never persisted."""


class GraphProjector(Protocol):
    def project(self, snapshot: GraphSnapshot) -> None: ...


@dataclass(frozen=True, slots=True)
class ManagedGraphInventory:
    node_keys: tuple[tuple[str, str], ...]
    relationship_keys: tuple[tuple[str, str, str, str, str], ...]


class GraphStore(GraphProjector, Protocol):
    def read_work(self, work_id: UUID) -> GraphSnapshot: ...

    def work_ids(self) -> tuple[UUID, ...]: ...

    def inventory(self) -> ManagedGraphInventory: ...

    def authorized_relationships(
        self,
        allowed_work_ids: Sequence[UUID],
        relationship_types: Sequence[str],
        *,
        source_work_id: UUID | None = None,
        area_id: UUID | None = None,
    ) -> tuple[GraphRelationship, ...]: ...

    def replace_all(self, snapshots: Sequence[GraphSnapshot]) -> None: ...

    def close(self) -> None: ...


class Neo4jGraphAdapter:
    """Owns all Cypher and mutates only nodes labeled ``ResearchMAPProjection``."""

    def __init__(self, uri: str, user: str, password: str, *, timeout_seconds: float = 10) -> None:
        self._driver: Driver = GraphDatabase.driver(
            uri,
            auth=(user, password),
            connection_timeout=timeout_seconds,
        )

    def close(self) -> None:
        self._driver.close()

    def ensure_schema(self) -> None:
        try:
            self._driver.execute_query(
                "CREATE CONSTRAINT researchmap_projection_identity IF NOT EXISTS "
                "FOR (n:ResearchMAPProjection) REQUIRE (n.kind, n.pg_id) IS UNIQUE"
            )
        except Exception:
            raise GraphAdapterUnavailable from None

    @staticmethod
    def _node_properties(node: GraphNode, work_id: UUID) -> dict[str, object]:
        values: dict[str, object] = dict(node.properties)
        values |= {
            "kind": node.label,
            "pg_id": str(node.pg_id),
            "projection_version": GRAPH_SCHEMA_VERSION,
        }
        if node.label == "ResearchOutput":
            values["research_work_id"] = str(work_id)
        return values

    @classmethod
    def _write_snapshot(cls, transaction: ManagedTransaction, snapshot: GraphSnapshot) -> None:
        work_id = str(snapshot.work_id)
        transaction.run(
            "MATCH ()-[r]->() WHERE r.researchmap_managed = true "
            "AND r.research_work_id = $work_id DELETE r",
            work_id=work_id,
        ).consume()
        output_ids = [str(node.pg_id) for node in snapshot.nodes if node.label == "ResearchOutput"]
        transaction.run(
            "MATCH (n:ResearchMAPProjection:ResearchOutput {research_work_id: $work_id}) "
            "WHERE NOT n.pg_id IN $output_ids DETACH DELETE n",
            work_id=work_id,
            output_ids=output_ids,
        ).consume()
        for node in snapshot.nodes:
            if node.label not in NODE_LABELS:
                raise ValueError("unsupported graph label")
            transaction.run(
                _NODE_MERGE_QUERIES[node.label],
                kind=node.label,
                pg_id=str(node.pg_id),
                properties=cls._node_properties(node, snapshot.work_id),
            ).consume()
        for relationship in snapshot.relationships:
            if relationship.relationship_type not in RELATIONSHIP_TYPES:
                raise ValueError("unsupported graph relationship type")
            properties: dict[str, object] = dict(relationship.properties)
            properties |= {
                "researchmap_managed": True,
                "research_work_id": work_id,
                "projection_version": GRAPH_SCHEMA_VERSION,
            }
            transaction.run(
                _RELATIONSHIP_MERGE_QUERIES[relationship.relationship_type],
                start_kind=relationship.start_label,
                start_id=str(relationship.start_pg_id),
                end_kind=relationship.end_label,
                end_id=str(relationship.end_pg_id),
                work_id=work_id,
                properties=properties,
            ).consume()
        transaction.run(
            "MATCH (n:ResearchMAPProjection:Researcher) "
            "WHERE NOT (n)-[{researchmap_managed: true}]->() DETACH DELETE n"
        ).consume()
        transaction.run(
            "MATCH (n:ResearchMAPProjection:ResearchArea) "
            "WHERE NOT ()-[{researchmap_managed: true}]->(n) DETACH DELETE n"
        ).consume()
        transaction.run(
            "MATCH (n:ResearchMAPProjection:Technology) "
            "WHERE NOT ()-[{researchmap_managed: true}]->(n) DETACH DELETE n"
        ).consume()

    def project(self, snapshot: GraphSnapshot) -> None:
        try:
            self.ensure_schema()
            with self._driver.session() as session:
                session.execute_write(self._write_snapshot, snapshot)
        except Exception:
            raise GraphAdapterUnavailable from None

    @staticmethod
    def _visible_properties(values: dict[str, object]) -> dict[str, str | int | bool]:
        hidden = {
            "kind",
            "pg_id",
            "projection_version",
            "research_work_id",
            "researchmap_managed",
        }
        return {
            key: value
            for key, value in values.items()
            if key not in hidden and isinstance(value, (str, int, bool))
        }

    def read_work(self, work_id: UUID) -> GraphSnapshot:
        try:
            with self._driver.session() as session:
                node_result = session.run(
                    "MATCH (n:ResearchMAPProjection) "
                    "WHERE (n:ResearchWork AND n.pg_id = $work_id) "
                    "OR EXISTS { MATCH (n)-[r]-() WHERE r.researchmap_managed = true "
                    "AND r.research_work_id = $work_id } "
                    "RETURN n.kind AS kind, n.pg_id AS pg_id, properties(n) AS properties",
                    work_id=str(work_id),
                )
                nodes = tuple(
                    GraphNode(
                        str(record["kind"]),
                        UUID(str(record["pg_id"])),
                        self._visible_properties(dict(record["properties"])),
                    )
                    for record in node_result
                )
                relationship_result = session.run(
                    "MATCH (a:ResearchMAPProjection)-[r]->(b:ResearchMAPProjection) "
                    "WHERE r.researchmap_managed = true AND r.research_work_id = $work_id "
                    "RETURN type(r) AS relationship_type, a.kind AS start_kind, "
                    "a.pg_id AS start_id, b.kind AS end_kind, b.pg_id AS end_id, "
                    "properties(r) AS properties",
                    work_id=str(work_id),
                )
                relationships = tuple(
                    GraphRelationship(
                        str(record["relationship_type"]),
                        str(record["start_kind"]),
                        UUID(str(record["start_id"])),
                        str(record["end_kind"]),
                        UUID(str(record["end_id"])),
                        self._visible_properties(dict(record["properties"])),
                    )
                    for record in relationship_result
                )
            return GraphSnapshot.build(
                work_id=work_id,
                nodes=nodes,
                relationships=relationships,
            )
        except GraphAdapterUnavailable:
            raise
        except Exception:
            raise GraphAdapterUnavailable from None

    def authorized_relationships(
        self,
        allowed_work_ids: Sequence[UUID],
        relationship_types: Sequence[str],
        *,
        source_work_id: UUID | None = None,
        area_id: UUID | None = None,
    ) -> tuple[GraphRelationship, ...]:
        """Traverse only the PostgreSQL-authorized work set supplied by the caller."""
        requested = tuple(dict.fromkeys(relationship_types))
        if not set(requested).issubset(RELATIONSHIP_TYPES):
            raise ValueError("unsupported graph relationship type")
        if not allowed_work_ids or not requested:
            return ()
        try:
            with self._driver.session() as session:
                records = session.run(
                    "MATCH (a:ResearchMAPProjection)-[r]->(b:ResearchMAPProjection) "
                    "WHERE r.researchmap_managed = true AND type(r) IN $relationship_types "
                    "AND ((type(r) = 'BELONGS_TO' AND a.kind = 'ResearchWork' "
                    "AND a.pg_id IN $allowed_work_ids AND b.kind = 'ResearchArea' "
                    "AND ($area_id IS NULL OR b.pg_id = $area_id)) "
                    "OR (type(r) <> 'BELONGS_TO' AND a.kind = 'ResearchWork' "
                    "AND b.kind = 'ResearchWork' AND a.pg_id IN $allowed_work_ids "
                    "AND b.pg_id IN $allowed_work_ids "
                    "AND ($source_work_id IS NULL OR a.pg_id = $source_work_id "
                    "OR b.pg_id = $source_work_id))) "
                    "RETURN type(r) AS relationship_type, a.kind AS start_kind, "
                    "a.pg_id AS start_id, b.kind AS end_kind, b.pg_id AS end_id, "
                    "properties(r) AS properties ORDER BY relationship_type, start_id, end_id",
                    relationship_types=list(requested),
                    allowed_work_ids=[str(item) for item in allowed_work_ids],
                    source_work_id=None if source_work_id is None else str(source_work_id),
                    area_id=None if area_id is None else str(area_id),
                )
                return tuple(
                    GraphRelationship(
                        str(record["relationship_type"]),
                        str(record["start_kind"]),
                        UUID(str(record["start_id"])),
                        str(record["end_kind"]),
                        UUID(str(record["end_id"])),
                        self._visible_properties(dict(record["properties"])),
                    )
                    for record in records
                )
        except GraphAdapterUnavailable:
            raise
        except Exception:
            raise GraphAdapterUnavailable from None

    def work_ids(self) -> tuple[UUID, ...]:
        try:
            records, _summary, _keys = self._driver.execute_query(
                "MATCH (n:ResearchMAPProjection:ResearchWork) "
                "RETURN n.pg_id AS pg_id ORDER BY n.pg_id"
            )
            return tuple(UUID(str(record["pg_id"])) for record in records)
        except Exception:
            raise GraphAdapterUnavailable from None

    def inventory(self) -> ManagedGraphInventory:
        try:
            with self._driver.session() as session:
                node_keys = tuple(
                    sorted(
                        (str(record["kind"]), str(record["pg_id"]))
                        for record in session.run(
                            "MATCH (n:ResearchMAPProjection) "
                            "RETURN n.kind AS kind, n.pg_id AS pg_id"
                        )
                    )
                )
                relationship_keys = tuple(
                    sorted(
                        (
                            str(record["relationship_type"]),
                            str(record["start_kind"]),
                            str(record["start_id"]),
                            str(record["end_kind"]),
                            str(record["end_id"]),
                        )
                        for record in session.run(
                            "MATCH (a:ResearchMAPProjection)-[r]->(b:ResearchMAPProjection) "
                            "WHERE r.researchmap_managed = true "
                            "RETURN type(r) AS relationship_type, a.kind AS start_kind, "
                            "a.pg_id AS start_id, b.kind AS end_kind, b.pg_id AS end_id"
                        )
                    )
                )
            return ManagedGraphInventory(node_keys, relationship_keys)
        except Exception:
            raise GraphAdapterUnavailable from None

    def replace_all(self, snapshots: Sequence[GraphSnapshot]) -> None:
        ordered = tuple(sorted(snapshots, key=lambda item: item.work_id))

        def replace(transaction: ManagedTransaction) -> None:
            transaction.run("MATCH (n:ResearchMAPProjection) DETACH DELETE n").consume()
            for snapshot in ordered:
                self._write_snapshot(transaction, snapshot)

        try:
            self.ensure_schema()
            with self._driver.session() as session:
                session.execute_write(replace)
        except Exception:
            raise GraphAdapterUnavailable from None


__all__ = [
    "GraphAdapterUnavailable",
    "GraphProjector",
    "GraphStore",
    "ManagedGraphInventory",
    "Neo4jGraphAdapter",
]
