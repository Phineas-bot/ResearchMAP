"""Reconciliation and controlled rebuild of the pgvector projections (RM-091).

The search documents, their states and the chunk and proposal embeddings are derived
from authoritative PostgreSQL rows. Recovery clears and recomputes them; it never
changes an authoritative row.

- Search documents are recomputed here, one version per transaction, so an
  interrupted rebuild resumes where it stopped.
- Chunk and proposal embeddings are caches that every check fills for the vectors it
  lacks, so clearing them is their rebuild: the next check recomputes them with the
  same pinned model.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, Engine, delete, func, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.documents_submissions.public import searchable_version_ids
from app.governance_audit.public import record_audit
from app.intelligence.embeddings import EmbedderProvider
from app.research_knowledge.search import (
    SEARCH_CONFIGURATION_VERSION,
    current_index_version,
    index_version,
    prepare_search_source,
    projection_values,
    upsert_projection,
)
from app.research_knowledge.tables import (
    document_chunk_embeddings,
    document_chunks,
    proposal_text_embeddings,
    research_search_documents,
    research_search_states,
)

DERIVED_TABLES = (
    research_search_documents,
    research_search_states,
    document_chunk_embeddings,
    proposal_text_embeddings,
)


@dataclass(frozen=True, slots=True)
class SearchReconciliation:
    expected: int
    missing: tuple[UUID, ...]
    stale: tuple[UUID, ...]
    not_ready: tuple[UUID, ...]
    unembedded: tuple[UUID, ...]
    extra: tuple[UUID, ...]
    mismatched_chunk_embeddings: int
    # Documents embedded under more than one model or preprocessing version: search
    # treats every one outside the current version as stale and degrades.
    index_versions: tuple[UUID, ...]

    @property
    def in_sync(self) -> bool:
        return not (
            self.missing
            or self.stale
            or self.not_ready
            or self.unembedded
            or self.extra
            or self.mismatched_chunk_embeddings
            or len(self.index_versions) > 1
        )


@dataclass(frozen=True, slots=True)
class SearchRebuild:
    cleared: bool
    projected: int
    skipped: int


def projection_counts(connection: Connection) -> dict[str, int]:
    """Row counts of every derived pgvector table, and search states by status."""
    counts = {
        table.name: connection.execute(select(func.count()).select_from(table)).scalar_one()
        for table in DERIVED_TABLES
    }
    for status, count in connection.execute(
        select(research_search_states.c.status, func.count()).group_by(
            research_search_states.c.status
        )
    ):
        counts[f"search_states_{str(status).lower()}"] = count
    return counts


def reconcile_search(connection: Connection) -> SearchReconciliation:
    """Compare the projection with authoritative sources without modifying either."""
    documents = {
        row["submission_version_id"]: row
        for row in connection.execute(
            select(
                research_search_documents.c.submission_version_id,
                research_search_documents.c.source_digest,
                research_search_documents.c.index_version_id,
                research_search_documents.c.embedding.is_not(None).label("embedded"),
            )
        ).mappings()
    }
    states = {
        row["submission_version_id"]: row
        for row in connection.execute(select(research_search_states)).mappings()
    }
    expected = searchable_version_ids(connection)
    missing: list[UUID] = []
    stale: list[UUID] = []
    not_ready: list[UUID] = []
    unembedded: list[UUID] = []
    for version_id in expected:
        prepared = prepare_search_source(connection, version_id)
        document = documents.get(version_id)
        state = states.get(version_id)
        if prepared is None or document is None or state is None:
            missing.append(version_id)
        elif document["source_digest"] != prepared.digest or state["source_digest"] != (
            prepared.digest
        ):
            stale.append(version_id)
        elif state["status"] != "READY":
            not_ready.append(version_id)
        elif not document["embedded"] or document["index_version_id"] is None:
            unembedded.append(version_id)
    extra = (set(documents) | set(states)) - set(expected)
    mismatched = connection.execute(
        select(func.count())
        .select_from(document_chunk_embeddings)
        .join(document_chunks, document_chunks.c.id == document_chunk_embeddings.c.chunk_id)
        .where(document_chunks.c.text_sha256 != document_chunk_embeddings.c.text_sha256)
    ).scalar_one()
    return SearchReconciliation(
        expected=len(expected),
        missing=tuple(missing),
        stale=tuple(stale),
        not_ready=tuple(not_ready),
        unembedded=tuple(unembedded),
        extra=tuple(sorted(extra)),
        mismatched_chunk_embeddings=mismatched,
        index_versions=tuple(
            sorted(
                {
                    document["index_version_id"]
                    for document in documents.values()
                    if document["index_version_id"] is not None
                }
            )
        ),
    )


def clear_projections(connection: Connection, *, now: datetime) -> None:
    """Delete every derived pgvector row. Index versions stay: analyses cite them."""
    for table in DERIVED_TABLES:
        connection.execute(delete(table))
    record_audit(
        connection,
        action="research_search.projections_cleared",
        resource_type="search_projection",
        resource_id=None,
        actor_user_id=None,
        actor_role="operator",
        occurred_at=now,
        details={"tables": [table.name for table in DERIVED_TABLES]},
    )


def _project(
    connection: Connection,
    version_id: UUID,
    embedders: EmbedderProvider,
    *,
    now: datetime,
) -> bool:
    prepared = prepare_search_source(connection, version_id)
    if prepared is None:
        return False
    text = "\n".join(
        [
            prepared.source.title,
            prepared.source.abstract,
            *prepared.source.keywords,
            prepared.permitted_text,
        ]
    )
    # A missing model raises ModelUnavailableError: recovery stops rather than
    # recording versions it could not embed.
    embedder = embedders.get()
    embedding = embedder.embed([text])[0]
    index_id = index_version(connection, embedder, now=now)
    upsert_projection(
        connection,
        projection_values(prepared, now=now, index_version_id=index_id, embedding=embedding),
    )
    state = {
        "research_work_id": prepared.source.research_work_id,
        "source_digest": prepared.digest,
        "status": "READY",
        "failure_code": None,
        "requested_at": now,
        "completed_at": now,
    }
    connection.execute(
        postgres_insert(research_search_states)
        .values(submission_version_id=version_id, **state)
        .on_conflict_do_update(
            index_elements=[research_search_states.c.submission_version_id], set_=state
        )
    )
    record_audit(
        connection,
        action="research_search.projection_rebuilt",
        resource_type="submission_version",
        resource_id=version_id,
        actor_user_id=None,
        actor_role="operator",
        occurred_at=now,
        details={"configuration_version": SEARCH_CONFIGURATION_VERSION},
    )
    return True


def _current(connection: Connection, version_id: UUID, index_id: UUID | None) -> bool:
    """Projected from the current source, by the current model and preprocessing."""
    prepared = prepare_search_source(connection, version_id)
    if prepared is None or index_id is None:
        return False
    row = connection.execute(
        select(research_search_states.c.status, research_search_documents.c.source_digest)
        .join(
            research_search_documents,
            research_search_documents.c.submission_version_id
            == research_search_states.c.submission_version_id,
        )
        .where(
            research_search_states.c.submission_version_id == version_id,
            research_search_states.c.source_digest == prepared.digest,
            research_search_documents.c.embedding.is_not(None),
            research_search_documents.c.index_version_id == index_id,
        )
    ).first()
    return row is not None and row.status == "READY" and row.source_digest == prepared.digest


def rebuild_search(
    engine: Engine,
    embedders: EmbedderProvider,
    *,
    now: Callable[[], datetime],
    resume: bool = False,
) -> SearchRebuild:
    """Clear and recompute the projections; ``resume`` keeps versions already current.

    Each version commits on its own, so an interruption loses at most one version and
    a resumed run finishes the rest.
    """
    if not resume:
        with engine.begin() as connection:
            clear_projections(connection, now=now())
    with engine.connect() as connection:
        version_ids = searchable_version_ids(connection)
        # A version embedded by another model is not current, even if its source is.
        index_id = current_index_version(connection, embedders.get().spec) if resume else None
    projected = 0
    skipped = 0
    for version_id in version_ids:
        with engine.begin() as connection:
            if resume and _current(connection, version_id, index_id):
                skipped += 1
                continue
            if _project(connection, version_id, embedders, now=now()):
                projected += 1
    return SearchRebuild(cleared=not resume, projected=projected, skipped=skipped)


__all__ = [
    "DERIVED_TABLES",
    "SearchRebuild",
    "SearchReconciliation",
    "clear_projections",
    "projection_counts",
    "rebuild_search",
    "reconcile_search",
]
