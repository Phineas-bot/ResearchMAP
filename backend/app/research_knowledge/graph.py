"""Deterministic contracts for the verified institutional graph projection.

The values here contain PostgreSQL identifiers and verified categorical facts only. They are
provider-neutral so Neo4j remains an adapter, never another domain model.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from uuid import UUID

GRAPH_SCHEMA_VERSION = "rm-096-v1"
NODE_LABELS = frozenset(
    {"ResearchWork", "Researcher", "ResearchOutput", "ResearchArea", "Technology"}
)
RELATIONSHIP_TYPES = frozenset(
    {
        "CONTRIBUTED_TO",
        "SUPERVISED",
        "REVIEWED",
        "PRODUCED",
        "BELONGS_TO",
        "USES",
        "RELATED_TO",
        "EXTENDS",
        "INSPIRED_BY",
    }
)
PropertyValue = str | int | bool


def _properties(values: Mapping[str, PropertyValue]) -> Mapping[str, PropertyValue]:
    return MappingProxyType(dict(sorted(values.items())))


@dataclass(frozen=True, slots=True)
class GraphNode:
    label: str
    pg_id: UUID
    properties: Mapping[str, PropertyValue]

    def __post_init__(self) -> None:
        if self.label not in NODE_LABELS:
            raise ValueError(f"unsupported graph node label: {self.label}")
        object.__setattr__(self, "properties", _properties(self.properties))

    @property
    def key(self) -> tuple[str, str]:
        return self.label, str(self.pg_id)

    def canonical(self) -> dict[str, object]:
        return {
            "label": self.label,
            "pg_id": str(self.pg_id),
            "properties": dict(self.properties),
        }


@dataclass(frozen=True, slots=True)
class GraphRelationship:
    relationship_type: str
    start_label: str
    start_pg_id: UUID
    end_label: str
    end_pg_id: UUID
    properties: Mapping[str, PropertyValue]

    def __post_init__(self) -> None:
        if self.relationship_type not in RELATIONSHIP_TYPES:
            raise ValueError(f"unsupported graph relationship type: {self.relationship_type}")
        if self.start_label not in NODE_LABELS or self.end_label not in NODE_LABELS:
            raise ValueError("graph relationship uses an unsupported node label")
        object.__setattr__(self, "properties", _properties(self.properties))

    @property
    def key(self) -> tuple[str, str, str, str, str]:
        return (
            self.relationship_type,
            self.start_label,
            str(self.start_pg_id),
            self.end_label,
            str(self.end_pg_id),
        )

    def canonical(self) -> dict[str, object]:
        return {
            "type": self.relationship_type,
            "start_label": self.start_label,
            "start_pg_id": str(self.start_pg_id),
            "end_label": self.end_label,
            "end_pg_id": str(self.end_pg_id),
            "properties": dict(self.properties),
        }


@dataclass(frozen=True, slots=True)
class GraphSnapshot:
    work_id: UUID
    nodes: tuple[GraphNode, ...]
    relationships: tuple[GraphRelationship, ...]
    digest: str

    @classmethod
    def build(
        cls,
        *,
        work_id: UUID,
        nodes: tuple[GraphNode, ...],
        relationships: tuple[GraphRelationship, ...],
    ) -> GraphSnapshot:
        ordered_nodes = tuple(sorted(nodes, key=lambda item: item.key))
        ordered_relationships = tuple(sorted(relationships, key=lambda item: item.key))
        document = {
            "schema_version": GRAPH_SCHEMA_VERSION,
            "work_id": str(work_id),
            "nodes": [item.canonical() for item in ordered_nodes],
            "relationships": [item.canonical() for item in ordered_relationships],
        }
        digest = hashlib.sha256(
            json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        return cls(work_id, ordered_nodes, ordered_relationships, digest)


@dataclass(frozen=True, slots=True)
class ReconciliationReport:
    work_id: UUID
    expected_digest: str
    actual_digest: str
    missing_nodes: tuple[GraphNode, ...]
    extra_nodes: tuple[GraphNode, ...]
    divergent_nodes: tuple[GraphNode, ...]
    missing_relationships: tuple[GraphRelationship, ...]
    extra_relationships: tuple[GraphRelationship, ...]
    divergent_relationships: tuple[GraphRelationship, ...]

    @property
    def in_sync(self) -> bool:
        return not any(
            (
                self.missing_nodes,
                self.extra_nodes,
                self.divergent_nodes,
                self.missing_relationships,
                self.extra_relationships,
                self.divergent_relationships,
            )
        )


def _differences[T](
    expected: tuple[T, ...], actual: tuple[T, ...], *, key: str = "key"
) -> tuple[tuple[T, ...], tuple[T, ...], tuple[T, ...]]:
    expected_by_key = {getattr(item, key): item for item in expected}
    actual_by_key = {getattr(item, key): item for item in actual}
    missing = tuple(
        expected_by_key[item] for item in sorted(expected_by_key.keys() - actual_by_key)
    )
    extra = tuple(actual_by_key[item] for item in sorted(actual_by_key.keys() - expected_by_key))
    divergent = tuple(
        expected_by_key[item]
        for item in sorted(expected_by_key.keys() & actual_by_key)
        if expected_by_key[item] != actual_by_key[item]
    )
    return missing, extra, divergent


def reconcile(expected: GraphSnapshot, actual: GraphSnapshot) -> ReconciliationReport:
    """Classify graph drift without mutating either store."""
    if expected.work_id != actual.work_id:
        raise ValueError("cannot reconcile snapshots for different ResearchWorks")
    missing_nodes, extra_nodes, divergent_nodes = _differences(expected.nodes, actual.nodes)
    missing_relationships, extra_relationships, divergent_relationships = _differences(
        expected.relationships, actual.relationships
    )
    return ReconciliationReport(
        work_id=expected.work_id,
        expected_digest=expected.digest,
        actual_digest=actual.digest,
        missing_nodes=missing_nodes,
        extra_nodes=extra_nodes,
        divergent_nodes=divergent_nodes,
        missing_relationships=missing_relationships,
        extra_relationships=extra_relationships,
        divergent_relationships=divergent_relationships,
    )
