"""Measure related-work ranking on the fixed labelled fixture.

    python -m app.research_knowledge.evaluate

Every proposal in a related group is a query, and the other members of its group
are the relevant results. The command ranks with exactly the rules the worker uses
and the pinned model, reports Recall@5 and mean reciprocal rank (MRR), and fails
when either falls below the recorded baseline in docs/intelligence/evaluation.md.
"""

import argparse
import json
import math
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from app.intelligence.embeddings import Embedder, OnnxEmbedder
from app.intelligence.model import DEFAULT_MODEL_DIR
from app.research_knowledge import evidence

FIXTURE = Path(__file__).with_name("fixtures") / "overlap-fixture-v1.json"
CUTOFF = 5
# The accepted baseline, recorded in docs/intelligence/evaluation.md: overlap-ranking-v1
# with the pinned model. all-MiniLM-L6-v2 reached it, and BGE-M3 int8 matches it (RM-106,
# ADR-018). Any drop fails, so a replacement needs a decision.
BASELINE_RECALL_AT_5 = 1.0
BASELINE_MRR = 1.0
_SAVED_AT = datetime(2026, 9, 27, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class Evaluation:
    queries: int
    recall_at_5: float
    mrr: float
    # Queries whose first related proposal was not ranked first, for error analysis.
    misses: tuple[str, ...]


def load_fixture(path: Path = FIXTURE) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


def evaluate(embedder: Embedder, fixture: Mapping[str, Any]) -> Evaluation:
    proposals: list[dict[str, Any]] = list(fixture["proposals"])
    by_id = {proposal["id"]: proposal for proposal in proposals}
    uuids = {key: uuid5(NAMESPACE_URL, f"researchmap/{fixture['name']}/{key}") for key in by_id}
    names = {value: key for key, value in uuids.items()}
    topics = {
        key: evidence.topic_text(item["title"], item["abstract"]) for key, item in by_id.items()
    }
    methods = {
        key: evidence.method_text(item["methodology_summary"]) for key, item in by_id.items()
    }
    topic_vectors = dict(zip(topics, embedder.embed(list(topics.values())), strict=True))
    method_keys = [key for key, text in methods.items() if text]
    method_vectors = dict(
        zip(method_keys, embedder.embed([methods[key] for key in method_keys]), strict=True)
    )
    groups: dict[str, list[str]] = {}
    for proposal in proposals:
        groups.setdefault(proposal["group"], []).append(proposal["id"])

    recalls: list[float] = []
    reciprocal_ranks: list[float] = []
    misses: list[str] = []
    for query, item in by_id.items():
        relevant = {key for key in groups[item["group"]] if key != query}
        if not relevant:
            continue
        candidates: list[evidence.Candidate] = []
        for other in by_id:
            if other == query:
                continue
            _, overlap = evidence.keyword_overlap(item["keywords"], by_id[other]["keywords"])
            method = None
            if query in method_vectors and other in method_vectors:
                method = evidence.similarity(_cosine(method_vectors[query], method_vectors[other]))
            candidates.append(
                evidence.Candidate(
                    version_id=uuids[other],
                    proposal_id=uuids[other],
                    saved_at=_SAVED_AT,
                    topic_similarity=evidence.similarity(
                        _cosine(topic_vectors[query], topic_vectors[other])
                    ),
                    method_similarity=method,
                    keyword_overlap=overlap,
                )
            )
        order = [
            names[candidate.version_id]
            for candidate in evidence.rank(candidates, limit=len(candidates))
        ]
        recalls.append(len(relevant & set(order[:CUTOFF])) / len(relevant))
        first = next(position for position, key in enumerate(order) if key in relevant)
        reciprocal_ranks.append(1 / (first + 1))
        if first > 0:
            misses.append(f"{query}: first related at rank {first + 1}, behind {order[0]}")
    return Evaluation(
        queries=len(recalls),
        recall_at_5=math.fsum(recalls) / len(recalls),
        mrr=math.fsum(reciprocal_ranks) / len(reciprocal_ranks),
        misses=tuple(misses),
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Measure related-work ranking on the fixed labelled fixture."
    )
    parser.add_argument(
        "--model-dir", default=os.getenv("OVERLAP_MODEL_DIR", DEFAULT_MODEL_DIR), type=Path
    )
    args = parser.parse_args(argv)
    embedder = OnnxEmbedder(args.model_dir)
    fixture = load_fixture()
    result = evaluate(embedder, fixture)
    passed = result.recall_at_5 >= BASELINE_RECALL_AT_5 - 1e-9 and result.mrr >= BASELINE_MRR - 1e-9
    print(
        json.dumps(
            {
                "fixture": fixture["name"],
                "model": f"{embedder.spec.name}@{embedder.spec.revision}",
                "preprocessing_version": evidence.PREPROCESSING_VERSION,
                "ranking_version": evidence.RANKING_VERSION,
                "queries": result.queries,
                "recall_at_5": round(result.recall_at_5, 4),
                "mrr": round(result.mrr, 4),
                "baseline": {"recall_at_5": BASELINE_RECALL_AT_5, "mrr": BASELINE_MRR},
                "passed": passed,
                "misses": list(result.misses),
            },
            indent=2,
        )
    )
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
