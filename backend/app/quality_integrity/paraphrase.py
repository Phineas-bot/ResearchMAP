"""Pure steps of paraphrase similarity v2 (RM-106, ADR-018).

Shortlist, confirmation choice, labels, boilerplate, grouping and coverage are plain
functions over vectors, scores and spans, so they are tested without models or a
database. The job wires them to stored pieces, the embedder and the reranker.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

Label = Literal["verbatim", "paraphrase", "related_topic"]
# Strongest first: a source's group takes the strongest label among its pairs.
LABEL_RANK: Mapping[Label, int] = {"verbatim": 0, "paraphrase": 1, "related_topic": 2}
# Only these count towards coverage: a related topic is not the same text.
COVERING: frozenset[Label] = frozenset({"verbatim", "paraphrase"})
PAIRS_PER_SOURCE = 5
_BLOCK_ROWS = 8192


@dataclass(frozen=True, slots=True)
class Thresholds:
    """Versioned configuration, recorded in each report's configuration digest."""

    # Word overlap (0..1) at or above which a pair is Verbatim.
    verbatim_overlap: float
    # Reranker score (0..1) at or above which a pair may be a Paraphrase.
    paraphrase_score: float
    # Probability (0..1) that the source passage entails the submission's: a confirmed
    # pair below it says something different in shared words, so it is a Related topic.
    entailment_score: float
    # Cosine at or above which a pair below the paraphrase score is a Related topic.
    related_cosine: float
    # Nearest corpus pieces kept for each target piece, and their minimum cosine.
    shortlist_size: int
    shortlist_cosine: float
    # Most pairs the reranker confirms in one report, highest cosine first.
    confirmation_cap: int
    # A wording found in at least this many corpus documents, and this share of them,
    # is boilerplate (declarations, acknowledgement templates) and never compared.
    boilerplate_documents: int
    boilerplate_share: float


# Owner-approved on 2026-10-11 (gate 2 of #111), measured on similarity-paraphrase-v1.
THRESHOLDS = Thresholds(
    verbatim_overlap=0.7,
    paraphrase_score=0.5,
    entailment_score=0.5,
    related_cosine=0.5,
    shortlist_size=5,
    shortlist_cosine=0.45,
    confirmation_cap=400,
    boilerplate_documents=3,
    boilerplate_share=0.2,
)


@dataclass(frozen=True, slots=True)
class Candidate:
    target: int
    source: int
    cosine: float


def shortlist(
    targets: NDArray[np.float32],
    sources: NDArray[np.float32],
    *,
    size: int,
    minimum: float,
) -> list[Candidate]:
    """The ``size`` nearest sources of each target with cosine >= ``minimum``.

    Exact search over unit vectors, in blocks so memory stays bounded however large the
    frozen corpus is. Ties keep the lower source index, so results are deterministic.
    """
    if targets.size == 0 or sources.size == 0 or size <= 0:
        return []
    best_scores = np.full((targets.shape[0], 0), -np.inf, dtype=np.float32)
    best_indices = np.zeros((targets.shape[0], 0), dtype=np.int64)
    for start in range(0, sources.shape[0], _BLOCK_ROWS):
        block = sources[start : start + _BLOCK_ROWS]
        scores = targets @ block.T
        indices = np.broadcast_to(
            np.arange(start, start + block.shape[0], dtype=np.int64), scores.shape
        )
        merged_scores = np.concatenate([best_scores, scores], axis=1)
        merged_indices = np.concatenate([best_indices, indices], axis=1)
        keep = min(size, merged_scores.shape[1])
        # Sort by score descending, then index ascending, and keep the best.
        order = np.lexsort((merged_indices, -merged_scores), axis=1)[:, :keep]
        best_scores = np.take_along_axis(merged_scores, order, axis=1)
        best_indices = np.take_along_axis(merged_indices, order, axis=1)
    found: list[Candidate] = []
    for target in range(targets.shape[0]):
        for score, source in zip(best_scores[target], best_indices[target], strict=True):
            if float(score) >= minimum:
                found.append(Candidate(target, int(source), round(float(score), 6)))
    return found


def for_confirmation(candidates: Iterable[Candidate], cap: int) -> list[Candidate]:
    """The ``cap`` most similar candidates; ties by target then source position."""
    ordered = sorted(candidates, key=lambda item: (-item.cosine, item.target, item.source))
    return ordered[:cap]


def label(
    *,
    overlap: float,
    score: float | None,
    entailment: float | None,
    cosine: float,
    thresholds: Thresholds,
) -> Label | None:
    """Verbatim, Paraphrase, Related topic, or None when the pair is dropped.

    ``score`` is None when the pair was not confirmed (beyond the confirmation cap), and
    ``entailment`` (source entails submission) when it wasn't checked. Either way the
    pair can still be Verbatim or a Related topic, never a Paraphrase.
    """
    if overlap >= thresholds.verbatim_overlap:
        return "verbatim"
    if (
        score is not None
        and score >= thresholds.paraphrase_score
        and entailment is not None
        and entailment >= thresholds.entailment_score
    ):
        return "paraphrase"
    if cosine >= thresholds.related_cosine:
        return "related_topic"
    return None


def boilerplate(
    digests_by_document: Mapping[str, Iterable[str]], thresholds: Thresholds
) -> frozenset[str]:
    """Normalized wordings shared by enough corpus documents to be templates."""
    documents = len(digests_by_document)
    if documents == 0:
        return frozenset()
    counts: dict[str, int] = {}
    for digests in digests_by_document.values():
        for digest in set(digests):
            counts[digest] = counts.get(digest, 0) + 1
    needed = max(thresholds.boilerplate_documents, thresholds.boilerplate_share * documents)
    return frozenset(digest for digest, count in counts.items() if count >= needed)


@dataclass(frozen=True, slots=True)
class LabelledPair:
    """A stored match, as the grouping and coverage need it."""

    ordinal: int
    source_research_work_id: str
    label: Label
    score: float
    # The target piece's span in whole-text offsets.
    target_start: int
    target_end: int


@dataclass(frozen=True, slots=True)
class SourceGroup:
    source_research_work_id: str
    strongest: Label
    # Share of the target's compared text inside this source's Verbatim and
    # Paraphrase pairs, from 0 to 1.
    coverage: float
    pair_count: int
    # The pairs shown: strongest label first, then highest score.
    shown: tuple[int, ...]


def _covered(spans: Iterable[tuple[int, int]]) -> int:
    total = 0
    current_start = current_end = -1
    for start, end in sorted(spans):
        if start > current_end:
            total += max(0, current_end - current_start)
            current_start, current_end = start, end
        else:
            current_end = max(current_end, end)
    total += max(0, current_end - current_start)
    return total


def coverage(pairs: Iterable[LabelledPair], compared_characters: int) -> float:
    """Share of compared target text inside Verbatim or Paraphrase pairs, 0 to 1."""
    if compared_characters <= 0:
        return 0.0
    covered = _covered(
        (item.target_start, item.target_end) for item in pairs if item.label in COVERING
    )
    return round(min(1.0, covered / compared_characters), 4)


def group_by_source(pairs: Sequence[LabelledPair], compared_characters: int) -> list[SourceGroup]:
    """One group per source project, strongest label first, then larger coverage."""
    by_source: dict[str, list[LabelledPair]] = {}
    for item in pairs:
        by_source.setdefault(item.source_research_work_id, []).append(item)
    groups: list[SourceGroup] = []
    for source, items in by_source.items():
        ordered = sorted(
            items, key=lambda item: (LABEL_RANK[item.label], -item.score, item.ordinal)
        )
        groups.append(
            SourceGroup(
                source_research_work_id=source,
                strongest=ordered[0].label,
                coverage=coverage(items, compared_characters),
                pair_count=len(items),
                shown=tuple(item.ordinal for item in ordered[:PAIRS_PER_SOURCE]),
            )
        )
    return sorted(
        groups,
        key=lambda group: (
            LABEL_RANK[group.strongest],
            -group.coverage,
            -group.pair_count,
            group.source_research_work_id,
        ),
    )


__all__ = [
    "COVERING",
    "THRESHOLDS",
    "LABEL_RANK",
    "PAIRS_PER_SOURCE",
    "Candidate",
    "Label",
    "LabelledPair",
    "SourceGroup",
    "Thresholds",
    "boilerplate",
    "coverage",
    "for_confirmation",
    "group_by_source",
    "label",
    "shortlist",
]
