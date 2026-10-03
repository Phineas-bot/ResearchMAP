"""Pure evidence materialization shared by similarity jobs and evaluations."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


class EvidenceChunk(Protocol):
    @property
    def id(self) -> UUID: ...

    @property
    def processing_run_id(self) -> UUID: ...

    @property
    def submission_version_id(self) -> UUID: ...

    @property
    def text(self) -> str: ...

    @property
    def text_sha256(self) -> str: ...

    @property
    def source_kind(self) -> str: ...

    @property
    def page_number(self) -> int | None: ...

    @property
    def start_offset(self) -> int: ...

    @property
    def end_offset(self) -> int: ...

    @property
    def ordinal(self) -> int: ...


class EvidenceMatch(Protocol):
    @property
    def target(self) -> EvidenceChunk: ...

    @property
    def source(self) -> EvidenceChunk: ...

    @property
    def score(self) -> float: ...


@dataclass(frozen=True, slots=True)
class SimilarityMatchEvidence:
    ordinal: int
    target_chunk_id: UUID
    source_chunk_id: UUID
    source_submission_version_id: UUID
    source_processing_run_id: UUID
    score: float
    target_text_sha256: str
    source_text_sha256: str
    target_coordinates: dict[str, str | int | None]
    source_coordinates: dict[str, str | int | None]
    target_excerpt: str
    source_excerpt: str


def materialize_similarity_evidence(
    matches: Sequence[EvidenceMatch],
) -> tuple[SimilarityMatchEvidence, ...]:
    """Retain explainable chunk spans and deterministic ordinals for persistence."""
    return tuple(
        SimilarityMatchEvidence(
            ordinal=ordinal,
            target_chunk_id=item.target.id,
            source_chunk_id=item.source.id,
            source_submission_version_id=item.source.submission_version_id,
            source_processing_run_id=item.source.processing_run_id,
            score=item.score,
            target_text_sha256=item.target.text_sha256,
            source_text_sha256=item.source.text_sha256,
            target_coordinates={
                "source_kind": item.target.source_kind,
                "page_number": item.target.page_number,
                "start_offset": item.target.start_offset,
                "end_offset": item.target.end_offset,
                "chunk_ordinal": item.target.ordinal,
            },
            source_coordinates={
                "source_kind": item.source.source_kind,
                "page_number": item.source.page_number,
                "start_offset": item.source.start_offset,
                "end_offset": item.source.end_offset,
                "chunk_ordinal": item.source.ordinal,
            },
            target_excerpt=item.target.text[:320],
            source_excerpt=item.source.text[:320],
        )
        for ordinal, item in enumerate(matches, start=1)
    )


__all__ = ["SimilarityMatchEvidence", "materialize_similarity_evidence"]
