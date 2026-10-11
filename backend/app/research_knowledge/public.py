"""Public projection and comparison boundary for exact-version document chunks."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.intelligence.embeddings import Embedder
from app.intelligence.model import ModelSpec
from app.research_knowledge.ranking import (
    ChunkVector,
    exclude_approved_template_chunks,
    rank_chunk_vectors,
)
from app.research_knowledge.tables import (
    document_chunk_embeddings,
    document_chunks,
    graph_projection_states,
    knowledge_index_versions,
    research_areas,
    research_search_states,
    research_work_areas,
)


@dataclass(frozen=True, slots=True)
class DocumentChunk:
    ordinal: int
    text: str
    text_sha256: str
    source_kind: Literal["pdf_page", "docx_character"]
    page_number: int | None
    start_offset: int
    end_offset: int


@dataclass(frozen=True, slots=True)
class StoredDocumentChunk(DocumentChunk):
    id: UUID
    processing_run_id: UUID
    submission_version_id: UUID


@dataclass(frozen=True, slots=True)
class ChunkSimilarity:
    target: StoredDocumentChunk
    source: StoredDocumentChunk
    score: float


@dataclass(frozen=True, slots=True)
class ChunkComparison:
    index_version_id: UUID
    matches: tuple[ChunkSimilarity, ...]
    approved_template_exclusions: int


def project_document_chunks(
    connection: Connection,
    *,
    processing_run_id: UUID,
    submission_version_id: UUID,
    chunks: tuple[DocumentChunk, ...],
    chunking_version: str,
    active_for_retrieval: bool,
    now: datetime,
) -> None:
    """Idempotently store one run's rebuildable chunks.

    Callers decide whether the run is complete. Retrieval code must additionally apply
    the exact SubmissionVersion visibility policy; ``active_for_retrieval`` is not an
    authorization grant.
    """
    for chunk in chunks:
        connection.execute(
            postgres_insert(document_chunks)
            .values(
                id=uuid4(),
                processing_run_id=processing_run_id,
                submission_version_id=submission_version_id,
                ordinal=chunk.ordinal,
                text=chunk.text,
                text_sha256=chunk.text_sha256,
                source_kind=chunk.source_kind,
                page_number=chunk.page_number,
                start_offset=chunk.start_offset,
                end_offset=chunk.end_offset,
                chunking_version=chunking_version,
                active_for_retrieval=active_for_retrieval,
                created_at=now,
            )
            .on_conflict_do_nothing(index_elements=["processing_run_id", "ordinal"])
        )


def chunks_for_run(connection: Connection, run_id: UUID) -> list[DocumentChunk]:
    rows = connection.execute(
        select(document_chunks)
        .where(document_chunks.c.processing_run_id == run_id)
        .order_by(document_chunks.c.ordinal)
    ).mappings()
    return [
        DocumentChunk(
            ordinal=row["ordinal"],
            text=row["text"],
            text_sha256=row["text_sha256"],
            source_kind=row["source_kind"],
            page_number=row["page_number"],
            start_offset=row["start_offset"],
            end_offset=row["end_offset"],
        )
        for row in rows
    ]


def stored_chunks_for_runs(
    connection: Connection, run_ids: Sequence[UUID]
) -> list[StoredDocumentChunk]:
    if not run_ids:
        return []
    rows = connection.execute(
        select(document_chunks)
        .where(
            document_chunks.c.processing_run_id.in_(list(run_ids)),
            document_chunks.c.active_for_retrieval.is_(True),
        )
        .order_by(document_chunks.c.processing_run_id, document_chunks.c.ordinal)
    ).mappings()
    return [
        StoredDocumentChunk(
            id=row["id"],
            processing_run_id=row["processing_run_id"],
            submission_version_id=row["submission_version_id"],
            ordinal=row["ordinal"],
            text=row["text"],
            text_sha256=row["text_sha256"],
            source_kind=row["source_kind"],
            page_number=row["page_number"],
            start_offset=row["start_offset"],
            end_offset=row["end_offset"],
        )
        for row in rows
    ]


def _index_identity(spec: ModelSpec, preprocessing_version: str) -> dict[str, object]:
    return {
        "model_name": spec.name,
        "model_revision": spec.revision,
        "weights_sha256": spec.weights_sha256,
        "dimensions": spec.dimensions,
        "preprocessing_version": preprocessing_version,
    }


def find_index_version(
    connection: Connection, spec: ModelSpec, preprocessing_version: str
) -> UUID | None:
    """The index version of this model and preprocessing, if vectors were ever made."""
    identity = _index_identity(spec, preprocessing_version)
    return connection.execute(
        select(knowledge_index_versions.c.id).where(
            *(knowledge_index_versions.c[name] == value for name, value in identity.items())
        )
    ).scalar_one_or_none()


def ensure_index_version(
    connection: Connection, spec: ModelSpec, preprocessing_version: str, *, now: datetime
) -> UUID:
    """One index version per model and preprocessing, so vectors are never mixed."""
    connection.execute(
        postgres_insert(knowledge_index_versions)
        .values(id=uuid4(), created_at=now, **_index_identity(spec, preprocessing_version))
        .on_conflict_do_nothing(constraint="uq_knowledge_index_versions_identity")
    )
    found = find_index_version(connection, spec, preprocessing_version)
    assert found is not None
    return found


def _chunk_index(connection: Connection, embedder: Embedder, *, now: datetime) -> UUID:
    return ensure_index_version(connection, embedder.spec, "submission-chunk-v1", now=now)


def compare_document_chunks(
    connection: Connection,
    embedder: Embedder,
    *,
    target_run_id: UUID,
    corpus_run_ids: Sequence[UUID],
    approved_template_hashes: frozenset[str],
    limit: int,
    now: datetime,
) -> ChunkComparison:
    """Compare only a caller-frozen corpus; this function grants no visibility."""
    index_id = _chunk_index(connection, embedder, now=now)
    target = stored_chunks_for_runs(connection, [target_run_id])
    sources = stored_chunks_for_runs(connection, corpus_run_ids)
    target, target_exclusions = exclude_approved_template_chunks(target, approved_template_hashes)
    sources, source_exclusions = exclude_approved_template_chunks(sources, approved_template_hashes)
    template_exclusions = target_exclusions + source_exclusions
    all_chunks = {item.id: item for item in (*target, *sources)}
    stored = {
        row["chunk_id"]: list(row["embedding"])
        for row in connection.execute(
            select(
                document_chunk_embeddings.c.chunk_id,
                document_chunk_embeddings.c.embedding,
            ).where(
                document_chunk_embeddings.c.index_version_id == index_id,
                document_chunk_embeddings.c.chunk_id.in_(list(all_chunks)),
            )
        ).mappings()
    }
    missing = [item for item in all_chunks.values() if item.id not in stored]
    vectors = embedder.embed([item.text for item in missing])
    for item, vector in zip(missing, vectors, strict=True):
        connection.execute(
            postgres_insert(document_chunk_embeddings)
            .values(
                index_version_id=index_id,
                chunk_id=item.id,
                submission_version_id=item.submission_version_id,
                processing_run_id=item.processing_run_id,
                text_sha256=item.text_sha256,
                embedding=vector,
                created_at=now,
            )
            .on_conflict_do_nothing(index_elements=["index_version_id", "chunk_id"])
        )
        stored[item.id] = vector
    ranked = rank_chunk_vectors(
        [ChunkVector(item, stored[item.id]) for item in target],
        [ChunkVector(item, stored[item.id]) for item in sources],
        limit=limit,
    )
    compared = tuple(ChunkSimilarity(item.target, item.source, item.score) for item in ranked)
    return ChunkComparison(index_id, compared, template_exclusions)


@dataclass(frozen=True, slots=True)
class VerifiedResearchArea:
    id: UUID
    name: str


def verified_research_areas(
    connection: Connection, research_work_id: UUID
) -> tuple[VerifiedResearchArea, ...]:
    """Active areas a person has verified for this work. Unverified, rejected, AI and
    similarity suggestions are never eligible for public use (RM-071)."""
    rows = connection.execute(
        select(research_areas.c.id, research_areas.c.name)
        .join(research_work_areas, research_work_areas.c.research_area_id == research_areas.c.id)
        .where(
            research_work_areas.c.research_work_id == research_work_id,
            research_work_areas.c.validation_state == "VERIFIED",
            research_areas.c.active.is_(True),
        )
        .order_by(research_areas.c.name, research_areas.c.id)
    )
    return tuple(VerifiedResearchArea(row.id, row.name) for row in rows)


__all__ = [
    "ensure_index_version",
    "find_index_version",
    "ActiveResearchArea",
    "ProjectionStates",
    "active_research_areas",
    "projection_states",
    "record_imported_areas",
    "VerifiedResearchArea",
    "verified_research_areas",
    "ChunkComparison",
    "ChunkSimilarity",
    "DocumentChunk",
    "StoredDocumentChunk",
    "chunks_for_run",
    "compare_document_chunks",
    "exclude_approved_template_chunks",
    "project_document_chunks",
    "stored_chunks_for_runs",
]


@dataclass(frozen=True, slots=True)
class ActiveResearchArea:
    id: UUID
    name: str


def active_research_areas(connection: Connection) -> tuple[ActiveResearchArea, ...]:
    """The active taxonomy, by name, for import reconciliation (RM-082)."""
    rows = connection.execute(
        select(research_areas.c.id, research_areas.c.name)
        .where(research_areas.c.active.is_(True))
        .order_by(research_areas.c.name, research_areas.c.id)
    )
    return tuple(ActiveResearchArea(row.id, row.name) for row in rows)


def record_imported_areas(
    connection: Connection,
    research_work_id: UUID,
    area_ids: Sequence[UUID],
    *,
    validated_by: UUID,
    source_record_id: UUID,
    now: datetime,
) -> None:
    """Record an imported work's reconciled areas as verified (RM-082).

    The approver validated the batch's mapping of each label to an active area, so the
    links carry the approver and the import record as their source.
    """
    for area_id in dict.fromkeys(area_ids):
        connection.execute(
            research_work_areas.insert().values(
                id=uuid4(),
                research_work_id=research_work_id,
                research_area_id=area_id,
                source_type="HISTORICAL_IMPORT",
                source_record_id=source_record_id,
                validation_state="VERIFIED",
                validated_by=validated_by,
                validated_at=now,
                created_at=now,
            )
        )


@dataclass(frozen=True, slots=True)
class ProjectionStates:
    graph: dict[UUID, str]
    search: dict[UUID, str]


def projection_states(
    connection: Connection, research_work_ids: Sequence[UUID], version_ids: Sequence[UUID]
) -> ProjectionStates:
    """Graph state per work and search state per version, for import status (RM-082)."""
    graph: dict[UUID, str] = {}
    if research_work_ids:
        graph = {
            row.research_work_id: row.status
            for row in connection.execute(
                select(
                    graph_projection_states.c.research_work_id, graph_projection_states.c.status
                ).where(graph_projection_states.c.research_work_id.in_(set(research_work_ids)))
            )
        }
    search: dict[UUID, str] = {}
    if version_ids:
        search = {
            row.submission_version_id: row.status
            for row in connection.execute(
                select(
                    research_search_states.c.submission_version_id, research_search_states.c.status
                ).where(research_search_states.c.submission_version_id.in_(set(version_ids)))
            )
        }
    return ProjectionStates(graph=graph, search=search)
