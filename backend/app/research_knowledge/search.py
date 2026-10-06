"""Authorized hybrid search over exact, rebuildable submission projections."""

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, Text, func, literal_column, select
from sqlalchemy import cast as sa_cast
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.documents_submissions.public import SearchSource, search_source
from app.identity.public import Principal
from app.intelligence.embeddings import Embedder, ModelUnavailableError
from app.intelligence.model import ModelSpec
from app.organization.public import get_department
from app.research_knowledge import ranking
from app.research_knowledge.public import stored_chunks_for_runs
from app.research_knowledge.tables import (
    knowledge_index_versions,
    research_search_documents,
    research_search_states,
)
from app.research_lifecycle.public import visible_work_search_query
from app.system.work import enqueue_job

SEARCH_JOB = "research_knowledge.project_search_document"
SEARCH_CONFIGURATION_VERSION = "hybrid-research-search-v1"
SEARCH_PREPROCESSING_VERSION = "research-search-v1"
MAX_INDEX_CHARACTERS = 100_000
MAX_RESULTS = 50
SAFE_FAILURES = frozenset({"model_unavailable", "index_unavailable"})
_WORDS = re.compile(r"[^\W_]+", re.UNICODE)


class SearchRuleError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class PreparedSearchSource:
    source: SearchSource
    permitted_text: str
    chunk_hashes: tuple[str, ...]
    digest: str


@dataclass(frozen=True, slots=True)
class SearchResult:
    research_work_id: UUID
    submission_version_id: UUID
    title: str
    abstract: str
    keywords: tuple[str, ...]
    research_type: str
    status: str
    department_id: UUID
    department_name: str
    submitted_at: datetime
    score: float
    keyword_score: float
    semantic_similarity: float | None
    matched_fields: tuple[str, ...]
    snippet: str


@dataclass(frozen=True, slots=True)
class SearchResponse:
    mode: Literal["HYBRID", "KEYWORD_ONLY"]
    index_state: Literal["READY", "STALE", "UNAVAILABLE"]
    degraded_reason: str | None
    configuration_version: str
    model: dict[str, Any] | None
    total: int
    research_type_facets: dict[str, int]
    department_facets: dict[UUID, tuple[str, int]]
    items: tuple[SearchResult, ...]
    next_cursor: str | None


def _digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def prepare_search_source(connection: Connection, version_id: UUID) -> PreparedSearchSource | None:
    source = search_source(connection, version_id)
    if source is None:
        return None
    chunks = stored_chunks_for_runs(connection, [source.processing_run_id])
    permitted_text = "\n".join(item.text for item in chunks)[:MAX_INDEX_CHARACTERS]
    chunk_hashes = tuple(item.text_sha256 for item in chunks)
    digest = _digest(
        {
            "submission_version_id": source.submission_version_id,
            "processing_run_id": source.processing_run_id,
            "source_sha256": source.source_sha256,
            "text_sha256": source.text_sha256,
            "title": source.title,
            "abstract": source.abstract,
            "keywords": source.keywords,
            "metadata_provenance": source.metadata_provenance,
            "chunk_hashes": chunk_hashes,
            "configuration_version": SEARCH_CONFIGURATION_VERSION,
        }
    )
    return PreparedSearchSource(source, permitted_text, chunk_hashes, digest)


def queue_search_projection(
    connection: Connection,
    version_id: UUID,
    *,
    correlation_id: UUID,
    now: datetime,
) -> bool:
    prepared = prepare_search_source(connection, version_id)
    if prepared is None:
        return False
    existing = (
        connection.execute(
            select(research_search_states).where(
                research_search_states.c.submission_version_id == version_id
            )
        )
        .mappings()
        .first()
    )
    if (
        existing is not None
        and existing["source_digest"] == prepared.digest
        and existing["status"] in {"QUEUED", "PROCESSING", "READY"}
    ):
        return False
    connection.execute(
        postgres_insert(research_search_states)
        .values(
            submission_version_id=version_id,
            research_work_id=prepared.source.research_work_id,
            source_digest=prepared.digest,
            status="QUEUED",
            failure_code=None,
            requested_at=now,
            completed_at=None,
        )
        .on_conflict_do_update(
            index_elements=[research_search_states.c.submission_version_id],
            set_={
                "research_work_id": prepared.source.research_work_id,
                "source_digest": prepared.digest,
                "status": "QUEUED",
                "failure_code": None,
                "requested_at": now,
                "completed_at": None,
            },
        )
    )
    enqueue_job(
        connection,
        kind=SEARCH_JOB,
        payload={"submission_version_id": str(version_id), "source_digest": prepared.digest},
        idempotency_key=f"research-search:{version_id}:{prepared.digest}",
        correlation_id=correlation_id,
        now=now,
        max_attempts=3,
    )
    return True


def index_version(connection: Connection, embedder: Embedder, *, now: datetime) -> UUID:
    spec = embedder.spec
    identity = {
        "model_name": spec.name,
        "model_revision": spec.revision,
        "weights_sha256": spec.weights_sha256,
        "dimensions": spec.dimensions,
        "preprocessing_version": SEARCH_PREPROCESSING_VERSION,
    }
    connection.execute(
        postgres_insert(knowledge_index_versions)
        .values(id=uuid4(), created_at=now, **identity)
        .on_conflict_do_nothing(constraint="uq_knowledge_index_versions_identity")
    )
    return connection.execute(
        select(knowledge_index_versions.c.id).where(
            *(knowledge_index_versions.c[name] == value for name, value in identity.items())
        )
    ).scalar_one()


def current_index_version(connection: Connection, spec: ModelSpec) -> UUID | None:
    """The index version of this model and the current preprocessing, if one exists."""
    return connection.execute(
        select(knowledge_index_versions.c.id).where(
            knowledge_index_versions.c.model_name == spec.name,
            knowledge_index_versions.c.model_revision == spec.revision,
            knowledge_index_versions.c.weights_sha256 == spec.weights_sha256,
            knowledge_index_versions.c.dimensions == spec.dimensions,
            knowledge_index_versions.c.preprocessing_version == SEARCH_PREPROCESSING_VERSION,
        )
    ).scalar_one_or_none()


def projection_values(
    prepared: PreparedSearchSource,
    *,
    now: datetime,
    index_version_id: UUID | None,
    embedding: list[float] | None,
) -> dict[str, Any]:
    source = prepared.source
    return {
        "id": uuid4(),
        "submission_version_id": source.submission_version_id,
        "submission_id": source.submission_id,
        "research_work_id": source.research_work_id,
        "processing_run_id": source.processing_run_id,
        "index_version_id": index_version_id,
        "configuration_version": SEARCH_CONFIGURATION_VERSION,
        "source_digest": prepared.digest,
        "title": source.title,
        "abstract": source.abstract,
        "keywords": list(source.keywords),
        "permitted_text": prepared.permitted_text,
        "metadata_provenance": source.metadata_provenance,
        "embedding": embedding,
        "submitted_at": source.submitted_at,
        "indexed_at": now,
    }


def upsert_projection(connection: Connection, values: dict[str, Any]) -> None:
    updates = {key: value for key, value in values.items() if key != "id"}
    connection.execute(
        postgres_insert(research_search_documents)
        .values(**values)
        .on_conflict_do_update(
            index_elements=[research_search_documents.c.submission_version_id], set_=updates
        )
    )


def _tokens(query: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(word.casefold() for word in _WORDS.findall(query) if len(word) > 1))


def _matched_fields(row: RowMapping, tokens: tuple[str, ...]) -> tuple[str, ...]:
    values = {
        "title": str(row["title"]).casefold(),
        "abstract": str(row["abstract"]).casefold(),
        "keywords": " ".join(str(item) for item in row["keywords"]).casefold(),
        "document text": str(row["permitted_text"]).casefold(),
    }
    return tuple(name for name, value in values.items() if any(token in value for token in tokens))


def _snippet(row: RowMapping, tokens: tuple[str, ...]) -> str:
    for value in (str(row["abstract"]), str(row["permitted_text"])):
        folded = value.casefold()
        positions = [folded.find(token) for token in tokens if folded.find(token) >= 0]
        if positions:
            start = max(0, min(positions) - 70)
            excerpt = value[start : start + 240].strip()
            return ("..." if start else "") + excerpt + ("..." if start + 240 < len(value) else "")
    return str(row["abstract"])[:240]


def _cursor(data: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).decode()


def _read_cursor(value: str) -> dict[str, Any]:
    try:
        decoded = json.loads(base64.urlsafe_b64decode(value.encode()).decode())
        if not isinstance(decoded, dict):
            raise ValueError
        return cast(dict[str, Any], decoded)
    except (ValueError, UnicodeError, json.JSONDecodeError) as error:
        raise SearchRuleError(
            422, "invalid_search_cursor", "The search cursor is invalid."
        ) from error


def search(
    connection: Connection,
    principal: Principal,
    embedder: Embedder | None,
    *,
    query: str,
    research_types: tuple[str, ...],
    department_ids: tuple[UUID, ...],
    limit: int,
    cursor: str | None,
    pinned_model: ModelSpec | None = None,
) -> SearchResponse:
    """`embedder` is None when the model can't be loaded. The index is then judged against
    `pinned_model`, so the response names the model, not the index, as the reason (RM-096).
    """
    normalized = " ".join(query.split())
    if len(normalized) < 2 or len(normalized) > 200:
        raise SearchRuleError(422, "invalid_search_query", "Search must be 2 to 200 characters.")
    if limit < 1 or limit > MAX_RESULTS:
        raise SearchRuleError(422, "invalid_page_size", "Page size must be between 1 and 50.")

    visible_works = visible_work_search_query(principal).subquery("visible_search_works")
    ranked = (
        select(
            research_search_documents,
            research_search_states.c.status.label("index_status"),
            research_search_states.c.source_digest.label("state_digest"),
            research_search_states.c.failure_code,
            visible_works.c.research_type,
            visible_works.c.work_status,
            visible_works.c.department_id,
            func.row_number()
            .over(
                partition_by=research_search_documents.c.research_work_id,
                order_by=(
                    research_search_documents.c.submitted_at.desc(),
                    research_search_documents.c.submission_version_id.desc(),
                ),
            )
            .label("work_rank"),
        )
        .join(
            research_search_states,
            research_search_states.c.submission_version_id
            == research_search_documents.c.submission_version_id,
        )
        .join(
            visible_works,
            visible_works.c.research_work_id == research_search_documents.c.research_work_id,
        )
        .subquery("authorized_search_documents")
    )
    conditions = [ranked.c.work_rank == 1]
    if research_types:
        conditions.append(ranked.c.research_type.in_(research_types))
    if department_ids:
        conditions.append(ranked.c.department_id.in_(department_ids))
    separator = literal_column("' '")
    document_text = (
        ranked.c.title
        + separator
        + ranked.c.abstract
        + separator
        + sa_cast(ranked.c.keywords, Text)
        + separator
        + ranked.c.permitted_text
    )
    keyword_rank = func.ts_rank_cd(
        func.to_tsvector(literal_column("'simple'::regconfig"), document_text),
        func.websearch_to_tsquery(literal_column("'simple'::regconfig"), normalized),
    )
    fuzzy_rank = func.similarity(ranked.c.title, normalized)
    rows = list(
        connection.execute(
            select(ranked, keyword_rank.label("text_rank"), fuzzy_rank.label("fuzzy_rank")).where(
                *conditions
            )
        ).mappings()
    )
    snapshot = _digest(
        sorted((str(row["submission_version_id"]), str(row["state_digest"])) for row in rows)
    )
    fingerprint = _digest(
        {
            "query": normalized.casefold(),
            "research_types": sorted(research_types),
            "department_ids": sorted(str(item) for item in department_ids),
            "configuration": SEARCH_CONFIGURATION_VERSION,
        }
    )
    after: tuple[float, str, str] | None = None
    if cursor is not None:
        decoded = _read_cursor(cursor)
        if decoded.get("fingerprint") != fingerprint:
            raise SearchRuleError(
                422, "search_cursor_mismatch", "The cursor belongs to a different search."
            )
        if decoded.get("snapshot") != snapshot:
            raise SearchRuleError(
                409, "search_snapshot_changed", "Search results changed; restart from page one."
            )
        try:
            after = (float(decoded["score"]), str(decoded["submitted_at"]), str(decoded["id"]))
        except (KeyError, TypeError, ValueError) as error:
            raise SearchRuleError(
                422, "invalid_search_cursor", "The search cursor is invalid."
            ) from error

    model: dict[str, Any] | None = None
    current_index_version_id: UUID | None = None
    query_vector: list[float] | None = None
    degraded_reason: str | None = None
    index_model = embedder.spec if embedder is not None else pinned_model
    if index_model is not None:
        current_index_version_id = current_index_version(connection, index_model)
    if embedder is None:
        degraded_reason = "model_unavailable"
    else:
        try:
            query_vector = embedder.embed([normalized])[0]
            model = {
                "name": embedder.spec.name,
                "revision": embedder.spec.revision,
                "weights_sha256": embedder.spec.weights_sha256,
                "dimensions": embedder.spec.dimensions,
                "preprocessing_version": SEARCH_PREPROCESSING_VERSION,
            }
        except (ModelUnavailableError, IndexError):
            degraded_reason = "model_unavailable"

    index_ready = bool(rows) and all(
        row["index_status"] == "READY"
        and row["source_digest"] == row["state_digest"]
        and row["embedding"] is not None
        and current_index_version_id is not None
        and row["index_version_id"] == current_index_version_id
        for row in rows
    )
    mode: Literal["HYBRID", "KEYWORD_ONLY"] = (
        "HYBRID" if query_vector is not None and index_ready else "KEYWORD_ONLY"
    )
    if not rows:
        index_state: Literal["READY", "STALE", "UNAVAILABLE"] = "UNAVAILABLE"
        degraded_reason = degraded_reason or "no_authorized_index"
    elif not index_ready:
        index_state = (
            "STALE" if any(row["embedding"] is not None for row in rows) else "UNAVAILABLE"
        )
        degraded_reason = degraded_reason or "visible_index_incomplete"
    else:
        # Ready even without the model: keyword-only then, with the model as the reason.
        index_state = "READY"

    tokens = _tokens(normalized)
    department_names = {
        department_id: department.name
        for department_id in {row["department_id"] for row in rows}
        if (department := get_department(connection, department_id)) is not None
    }
    scored: list[tuple[tuple[float, str, str], SearchResult]] = []
    research_facets: dict[str, int] = {}
    department_facets: dict[UUID, tuple[str, int]] = {}
    for row in rows:
        research_type = str(row["research_type"])
        research_facets[research_type] = research_facets.get(research_type, 0) + 1
        department_id = row["department_id"]
        department_name = department_names.get(department_id, "Unknown department")
        department_facets[department_id] = (
            department_name,
            department_facets.get(department_id, (department_name, 0))[1] + 1,
        )
        calculated = ranking.hybrid_score(
            text_rank=float(row["text_rank"]),
            fuzzy_rank=float(row["fuzzy_rank"]),
            query_vector=query_vector if mode == "HYBRID" else None,
            embedding=cast(list[float], row["embedding"]) if mode == "HYBRID" else None,
        )
        keyword = calculated.keyword
        semantic = calculated.semantic
        score = calculated.total
        key = (round(score, 8), row["submitted_at"].isoformat(), str(row["research_work_id"]))
        result = SearchResult(
            research_work_id=row["research_work_id"],
            submission_version_id=row["submission_version_id"],
            title=str(row["title"]),
            abstract=str(row["abstract"]),
            keywords=tuple(str(item) for item in row["keywords"]),
            research_type=research_type,
            status=str(row["work_status"]),
            department_id=department_id,
            department_name=department_name,
            submitted_at=row["submitted_at"],
            score=score,
            keyword_score=keyword,
            semantic_similarity=semantic,
            matched_fields=_matched_fields(row, tokens),
            snippet=_snippet(row, tokens),
        )
        scored.append((key, result))
    scored.sort(key=lambda item: (-item[0][0], item[0][1], item[0][2]), reverse=False)
    if after is not None:
        after_key = (-after[0], after[1], after[2])
        scored = [item for item in scored if (-item[0][0], item[0][1], item[0][2]) > after_key]
    page = scored[:limit]
    next_cursor = None
    if len(scored) > limit and page:
        key = page[-1][0]
        next_cursor = _cursor(
            {
                "fingerprint": fingerprint,
                "snapshot": snapshot,
                "score": key[0],
                "submitted_at": key[1],
                "id": key[2],
            }
        )
    return SearchResponse(
        mode=mode,
        index_state=index_state,
        degraded_reason=degraded_reason,
        configuration_version=SEARCH_CONFIGURATION_VERSION,
        model=model,
        total=len(rows),
        research_type_facets=research_facets,
        department_facets=department_facets,
        items=tuple(item[1] for item in page),
        next_cursor=next_cursor,
    )


__all__ = [
    "SAFE_FAILURES",
    "SEARCH_CONFIGURATION_VERSION",
    "SEARCH_JOB",
    "PreparedSearchSource",
    "SearchResponse",
    "SearchResult",
    "SearchRuleError",
    "current_index_version",
    "index_version",
    "prepare_search_source",
    "projection_values",
    "queue_search_projection",
    "search",
    "upsert_projection",
]
