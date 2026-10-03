"""Pure production ranking boundaries shared by runtime workflows and evaluations."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class HybridScore:
    keyword: float
    semantic: float | None
    total: float


def hybrid_score(
    *,
    text_rank: float,
    fuzzy_rank: float,
    query_vector: Sequence[float] | None,
    embedding: Sequence[float] | None,
) -> HybridScore:
    """Apply the production hybrid-search score and its bounded components."""
    keyword = min(1.0, max(0.0, text_rank + fuzzy_rank))
    semantic = None
    if query_vector is not None and embedding is not None:
        semantic = max(
            0.0,
            min(1.0, sum(a * b for a, b in zip(query_vector, embedding, strict=True))),
        )
    total = keyword if semantic is None else 0.45 * keyword + 0.55 * semantic
    return HybridScore(keyword, semantic, total)


class RankableChunk(Protocol):
    @property
    def text_sha256(self) -> str: ...

    @property
    def submission_version_id(self) -> object: ...

    @property
    def ordinal(self) -> int: ...


@dataclass(frozen=True, slots=True)
class ChunkVector[ChunkT: RankableChunk]:
    chunk: ChunkT
    vector: Sequence[float]


@dataclass(frozen=True, slots=True)
class RankedChunkPair[ChunkT: RankableChunk]:
    target: ChunkT
    source: ChunkT
    score: float


def exclude_approved_template_chunks[ChunkT: RankableChunk](
    chunks: Sequence[ChunkT], approved_hashes: frozenset[str]
) -> tuple[list[ChunkT], int]:
    """Apply the versioned template allowlist without interpreting document text."""
    kept = [item for item in chunks if item.text_sha256 not in approved_hashes]
    return kept, len(chunks) - len(kept)


def rank_chunk_vectors[ChunkT: RankableChunk](
    targets: Sequence[ChunkVector[ChunkT]],
    sources: Sequence[ChunkVector[ChunkT]],
    *,
    limit: int,
) -> tuple[RankedChunkPair[ChunkT], ...]:
    """Rank production chunk pairs while retaining their exact span-bearing records."""
    compared = [
        RankedChunkPair(
            target=target.chunk,
            source=source.chunk,
            score=float(
                sum(left * right for left, right in zip(target.vector, source.vector, strict=True))
            ),
        )
        for target in targets
        for source in sources
    ]
    compared.sort(
        key=lambda item: (
            -item.score,
            str(item.source.submission_version_id),
            item.source.ordinal,
            item.target.ordinal,
        )
    )
    return tuple(compared[:limit])


__all__ = [
    "ChunkVector",
    "HybridScore",
    "RankedChunkPair",
    "exclude_approved_template_chunks",
    "hybrid_score",
    "rank_chunk_vectors",
]
