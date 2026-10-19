"""Paraphrase similarity evaluation on ``similarity-paraphrase-v1`` (RM-106, ADR-018).

Two steps, so CI never needs the models:

- **record** (``--record``, with the built int8 models): score every labelled pair with
  word overlap, BGE-M3 cosine and the reranker, and the document case's full cosine and
  confirmation matrices. The scores are committed beside the dataset.
- **evaluate** (default): label the recorded pairs with the production ``label`` rule
  and thresholds, report per-label precision, recall and F1 with a confusion matrix
  for each split, list every error for qualitative analysis, and run the document case
  through the production shortlist, grouping and coverage. ``--tune`` searches the
  thresholds on the tune split only and reports them on the held-out test split.

Labels are evidence for a reviewer, never a misconduct finding; the floors below only
protect this fixture from an unnoticed regression.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

_BACKEND = Path(__file__).resolve().parents[2] / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.quality_integrity.paraphrase import (  # noqa: E402
    LabelledPair,
    Thresholds,
    coverage,
    group_by_source,
    label,
    shortlist,
)
from app.quality_integrity.pieces import word_overlap  # noqa: E402

ROOT = Path(__file__).resolve().parent
DATASET = ROOT / "datasets" / "similarity-paraphrase-v1.json"
RECORDING = ROOT / "recordings" / "similarity-paraphrase-v1-scores.json"
LABELS = ("verbatim", "paraphrase", "related_topic", "none")
# Regression floors for this fixture only, on the held-out split with the approved
# thresholds. They are never workflow, misconduct or academic thresholds.
FLOOR_TEST_MACRO_F1 = 0.84
FLOOR_TEST_PARAPHRASE_RECALL = 0.93
EXPECTED: Mapping[str, str] = {
    "verbatim": "verbatim",
    "near_verbatim": "verbatim",
    "paraphrase": "paraphrase",
    "translation": "paraphrase",
    "related": "related_topic",
    "hard_negative": "related_topic",
    "unrelated": "none",
}


@dataclass(frozen=True, slots=True)
class Pair:
    group: str
    split: str
    kind: str
    expected: str
    left: str
    right: str


def load(path: Path = DATASET) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    manifest = data["dataset"]
    if manifest["kind"] != "synthetic" or manifest["contains_private_research"]:
        raise ValueError("only synthetic data without private research may be evaluated")
    return data


def digest(path: Path = DATASET) -> str:
    """The dataset's SHA-256 with LF line endings, the same on every checkout."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def pairs(data: Mapping[str, Any]) -> list[Pair]:
    groups = data["groups"]
    found: list[Pair] = []
    for index, group in enumerate(groups):
        variants = [
            ("verbatim", group["original"]),
            ("near_verbatim", group["near_verbatim"]),
            ("paraphrase", group["paraphrase"]),
            ("translation", group["translation"]),
            ("related", group["related"]),
        ]
        if group.get("hard_negative"):
            variants.append(("hard_negative", group["hard_negative"]))
        variants.append(("unrelated", groups[(index + 1) % len(groups)]["paraphrase"]))
        for kind, text in variants:
            found.append(
                Pair(group["id"], group["split"], kind, EXPECTED[kind], group["original"], text)
            )
    return found


def _document(data: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The document case's target pieces and source pieces, with their expectations."""
    groups = {group["id"]: group for group in data["groups"]}
    case = data["documents"]
    targets = [
        {
            "text": item.get("original_text") or groups[item["group"]][item["variant"]],
            "expected_source": item["expected_source"],
            "expected_label": item["expected_label"],
        }
        for item in case["target"]
    ]
    sources = [
        {"source": source["id"], "text": groups[group]["original"]}
        for source in case["sources"]
        for group in source["groups"]
    ]
    return targets, sources


# Recording (models needed)


def record(
    data: Mapping[str, Any], embedder: Any, reranker: Any, entailment: Any
) -> dict[str, Any]:
    labelled = pairs(data)
    targets, sources = _document(data)
    texts = sorted(
        {text for pair in labelled for text in (pair.left, pair.right)}
        | {item["text"] for item in targets + sources}
    )
    vectors = dict(zip(texts, np.asarray(embedder.embed(texts), dtype=np.float32), strict=True))
    scores = reranker.score([(pair.left, pair.right) for pair in labelled])
    # The original is the source; the variant stands for the submission's passage.
    forward = [(pair.left, pair.right) for pair in labelled]
    entails = entailment.entails(forward + [(right, left) for left, right in forward])
    document_pairs = [(target["text"], source["text"]) for target in targets for source in sources]
    document_scores = reranker.score(document_pairs)
    document_entails = entailment.entails([(right, left) for left, right in document_pairs])
    return {
        "dataset_sha256": digest(),
        "embedding_model": asdict(embedder.spec),
        "confirmation_model": asdict(reranker.spec),
        "entailment_model": asdict(entailment.spec),
        "pairs": [
            {
                "group": pair.group,
                "kind": pair.kind,
                "word_overlap": round(word_overlap(pair.left, pair.right), 6),
                "cosine": round(float(vectors[pair.left] @ vectors[pair.right]), 6),
                "confirmation": round(float(score), 6),
                # Source entails submission (the rule), and the reverse for analysis.
                "entailment": round(entails[index], 6),
                "entailment_reverse": round(entails[index + len(labelled)], 6),
            }
            for index, (pair, score) in enumerate(zip(labelled, scores, strict=True))
        ],
        "document": {
            "cosine": [
                [round(float(vectors[t["text"]] @ vectors[s["text"]]), 6) for s in sources]
                for t in targets
            ],
            "confirmation": [
                [
                    round(float(document_scores[row * len(sources) + column]), 6)
                    for column in range(len(sources))
                ]
                for row in range(len(targets))
            ],
            "word_overlap": [
                [round(word_overlap(t["text"], s["text"]), 6) for s in sources] for t in targets
            ],
            "entailment": [
                [
                    round(document_entails[row * len(sources) + column], 6)
                    for column in range(len(sources))
                ]
                for row in range(len(targets))
            ],
        },
    }


# Evaluation (recorded scores only)


def _predict(score: Mapping[str, Any], thresholds: Thresholds) -> str:
    if score["cosine"] < thresholds.shortlist_cosine:
        return "none"  # Never shortlisted, as in production.
    found = label(
        overlap=score["word_overlap"],
        score=score["confirmation"],
        entailment=score["entailment"],
        cosine=score["cosine"],
        thresholds=thresholds,
    )
    return found or "none"


def _metrics(rows: Sequence[tuple[str, str]]) -> dict[str, Any]:
    confusion = {expected: dict.fromkeys(LABELS, 0) for expected in LABELS}
    for expected, predicted in rows:
        confusion[expected][predicted] += 1
    per_label: dict[str, dict[str, float]] = {}
    for name in LABELS:
        true_positive = confusion[name][name]
        predicted = sum(confusion[expected][name] for expected in LABELS)
        actual = sum(confusion[name].values())
        precision = true_positive / predicted if predicted else 0.0
        recall = true_positive / actual if actual else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_label[name] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "support": actual,
        }
    return {
        "pairs": len(rows),
        "accuracy": round(sum(e == p for e, p in rows) / len(rows), 4) if rows else 0.0,
        "macro_f1": round(sum(item["f1"] for item in per_label.values()) / len(LABELS), 4),
        "labels": per_label,
        "confusion": confusion,
    }


def evaluate_pairs(
    data: Mapping[str, Any], recording: Mapping[str, Any], thresholds: Thresholds
) -> dict[str, Any]:
    labelled = pairs(data)
    scores = recording["pairs"]
    if len(scores) != len(labelled):
        raise ValueError("the recording does not match the dataset")
    results: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    for split in ("tune", "test", "all"):
        rows: list[tuple[str, str]] = []
        for pair, score in zip(labelled, scores, strict=True):
            if (pair.group, pair.kind) != (score["group"], score["kind"]):
                raise ValueError("the recording does not match the dataset")
            if split != "all" and pair.split != split:
                continue
            predicted = _predict(score, thresholds)
            rows.append((pair.expected, predicted))
            if split == "all" and predicted != pair.expected:
                errors.append(
                    {
                        "group": pair.group,
                        "split": pair.split,
                        "kind": pair.kind,
                        "expected": pair.expected,
                        "predicted": predicted,
                        "scores": {
                            key: score[key]
                            for key in ("word_overlap", "cosine", "confirmation", "entailment")
                        },
                    }
                )
        results[split] = _metrics(rows)
    results["by_kind"] = {
        kind: {
            name: [
                min(score[name] for score in chosen),
                float(np.median([score[name] for score in chosen])),
                max(score[name] for score in chosen),
            ]
            for name in ("word_overlap", "cosine", "confirmation", "entailment")
        }
        for kind in EXPECTED
        if (chosen := [score for score in scores if score["kind"] == kind])
    }
    results["errors"] = errors
    return results


def evaluate_document(
    data: Mapping[str, Any], recording: Mapping[str, Any], thresholds: Thresholds
) -> dict[str, Any]:
    """The production shortlist, labels, grouping and coverage on the document case."""
    targets, sources = _document(data)
    matrix = np.asarray(recording["document"]["cosine"], dtype=np.float32)
    confirmation = recording["document"]["confirmation"]
    overlaps = recording["document"]["word_overlap"]
    entailments = recording["document"]["entailment"]
    # Passing the cosine matrix as the targets and the identity as the sources makes the
    # production shortlist rank exactly the recorded cosines.
    candidates = shortlist(
        matrix,
        np.eye(len(sources), dtype=np.float32),
        size=thresholds.shortlist_size,
        minimum=thresholds.shortlist_cosine,
    )
    best: dict[tuple[int, str], LabelledPair] = {}
    lengths = [len(item["text"]) for item in targets]
    starts = list(itertools.accumulate([0, *lengths[:-1]]))
    for ordinal, item in enumerate(candidates, start=1):
        found = label(
            overlap=overlaps[item.target][item.source],
            score=confirmation[item.target][item.source],
            entailment=entailments[item.target][item.source],
            cosine=item.cosine,
            thresholds=thresholds,
        )
        if found is None:
            continue
        source = sources[item.source]["source"]
        pair = LabelledPair(
            ordinal,
            source,
            found,
            confirmation[item.target][item.source],
            starts[item.target],
            starts[item.target] + lengths[item.target],
        )
        key = (item.target, source)
        if key not in best:
            best[key] = pair
    kept = list(best.values())
    groups = group_by_source(kept, sum(lengths))
    expected = []
    for start, target in zip(starts, targets, strict=True):
        found_pairs = [pair for pair in kept if pair.target_start == start]
        strongest = min(
            found_pairs,
            key=lambda pair: ("verbatim", "paraphrase", "related_topic").index(pair.label),
            default=None,
        )
        expected.append(
            {
                "expected_source": target["expected_source"],
                "expected_label": target["expected_label"],
                "found_source": None if strongest is None else strongest.source_research_work_id,
                "found_label": None if strongest is None else strongest.label,
            }
        )
    correct = sum(
        item["expected_source"] == item["found_source"]
        and item["expected_label"] == item["found_label"]
        for item in expected
    )
    covered_expected = sum(
        length
        for length, target in zip(lengths, targets, strict=True)
        if target["expected_label"] in {"verbatim", "paraphrase"}
    ) / sum(lengths)
    return {
        "pieces": expected,
        "pieces_correct": correct,
        "pieces_total": len(expected),
        "coverage": coverage(kept, sum(lengths)),
        "expected_coverage": round(covered_expected, 4),
        "sources": [
            {
                "source": group.source_research_work_id,
                "strongest": group.strongest,
                "coverage": group.coverage,
                "pairs": group.pair_count,
            }
            for group in groups
        ],
    }


def tune(data: Mapping[str, Any], recording: Mapping[str, Any], base: Thresholds) -> Thresholds:
    """The thresholds with the best macro F1 on the tune split; ties prefer stricter."""
    labelled = pairs(data)
    scores = [s for p, s in zip(labelled, recording["pairs"], strict=True) if p.split == "tune"]
    expected = [p.expected for p in labelled if p.split == "tune"]
    # Only the entailment threshold is searched; the others were approved at gate 2.
    best: tuple[tuple[float, ...], Thresholds] | None = None
    for entail in np.arange(0.05, 0.96, 0.05):
        overlap, paraphrase, related, floor = (
            base.verbatim_overlap,
            base.paraphrase_score,
            base.related_cosine,
            base.shortlist_cosine,
        )
        candidate = Thresholds(
            verbatim_overlap=round(float(overlap), 3),
            paraphrase_score=round(float(paraphrase), 3),
            entailment_score=round(float(entail), 3),
            related_cosine=round(float(related), 3),
            shortlist_size=base.shortlist_size,
            shortlist_cosine=round(float(floor), 3),
            confirmation_cap=base.confirmation_cap,
            boilerplate_documents=base.boilerplate_documents,
            boilerplate_share=base.boilerplate_share,
        )
        rows = [
            (want, _predict(score, candidate)) for want, score in zip(expected, scores, strict=True)
        ]
        quality = _metrics(rows)["macro_f1"]
        # Ties prefer the lower threshold: it keeps more real paraphrases.
        key = (quality, -candidate.entailment_score)
        if best is None or key > best[0]:
            best = (key, candidate)
    assert best is not None
    return best[1]


def report(
    data: Mapping[str, Any], recording: Mapping[str, Any], thresholds: Thresholds
) -> dict[str, Any]:
    if recording["dataset_sha256"] != digest():
        raise ValueError("the recording was made on another version of the dataset")
    return {
        "dataset": data["dataset"]["id"],
        "dataset_sha256": recording["dataset_sha256"],
        "embedding_model": recording["embedding_model"],
        "confirmation_model": recording["confirmation_model"],
        "entailment_model": recording["entailment_model"],
        "thresholds": asdict(thresholds),
        "pairs": evaluate_pairs(data, recording, thresholds),
        "document": evaluate_document(data, recording, thresholds),
        "advisory": "Evidence for a reviewer; never a misconduct finding.",
    }


def errors_by_kind(found: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in found:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    return counts
