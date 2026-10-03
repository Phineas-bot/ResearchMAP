"""Deterministic RM-090 evaluation runner over approved versioned fixtures.

The suite deliberately separates measured behavior from academic or workflow policy.
Regression floors protect only this fixed fixture; they never label research or set a
product threshold.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import shlex
import statistics
import subprocess
import sys
import time
import tracemalloc
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
CAPABILITIES = (
    "extraction",
    "retrieval",
    "overlap",
    "similarity",
    "classification",
    "explanation",
)
THRESHOLD_POLICY = "fixture regression only; never a workflow signal"


class EvaluationDataError(ValueError):
    """The fixture or configuration is unsafe, incomplete, or unsupported."""


def load_json(source: Path | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(source, Path):
        try:
            value = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise EvaluationDataError(f"cannot load {source}: {error}") from error
    else:
        value = dict(source)
    if not isinstance(value, dict):
        raise EvaluationDataError("evaluation input must be a JSON object")
    return value


def _digest(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _backend_imports() -> tuple[Any, Any, Any, Any]:
    backend = str(BACKEND)
    if backend not in sys.path:
        sys.path.insert(0, backend)
    from app.documents_submissions.metadata_extraction import extract_metadata
    from app.intelligence.embeddings import HashingEmbedder
    from app.research_knowledge import evidence, ranking

    return extract_metadata, HashingEmbedder, evidence, ranking


def _similarity_evidence_import() -> Any:
    backend = str(BACKEND)
    if backend not in sys.path:
        sys.path.insert(0, backend)
    from app.quality_integrity import similarity_evidence

    return similarity_evidence


def _validate(manifest: Mapping[str, Any], configuration: Mapping[str, Any]) -> None:
    if manifest.get("schema_version") != 1 or configuration.get("schema_version") != 1:
        raise EvaluationDataError("schema_version must equal 1")
    dataset = manifest.get("dataset")
    if not isinstance(dataset, dict):
        raise EvaluationDataError("dataset metadata is required")
    if (
        dataset.get("authorization") not in {"synthetic", "approved_anonymized"}
        or dataset.get("contains_private_research") is not False
    ):
        raise EvaluationDataError(
            "evaluation data must be synthetic or approved anonymized "
            "and contain no private research"
        )
    for key in ("id", "version", "provenance", "limitations"):
        if not dataset.get(key):
            raise EvaluationDataError(f"dataset.{key} is required")
    capabilities = manifest.get("capabilities")
    if not isinstance(capabilities, dict) or set(capabilities) != set(CAPABILITIES):
        raise EvaluationDataError("the fixture must define all six intelligence capabilities")
    configured = configuration.get("capabilities")
    if not isinstance(configured, dict) or set(configured) != set(CAPABILITIES):
        raise EvaluationDataError("the configuration must define all six intelligence capabilities")
    for name in CAPABILITIES:
        block = capabilities[name]
        cases = block.get("cases") if isinstance(block, dict) else None
        if not isinstance(cases, list) or not cases:
            raise EvaluationDataError(f"{name} must contain cases")
        behaviors = {case.get("expected_behavior") for case in cases if isinstance(case, dict)}
        if behaviors != {"success", "failure"}:
            raise EvaluationDataError(f"{name} must contain success and failure cases")


def _round(value: float) -> float:
    return round(value, 6)


def _set_metrics(pairs: Sequence[tuple[set[str], set[str]]]) -> dict[str, float]:
    true_positive = sum(len(expected & predicted) for expected, predicted in pairs)
    false_positive = sum(len(predicted - expected) for expected, predicted in pairs)
    false_negative = sum(len(expected - predicted) for expected, predicted in pairs)
    precision = (
        true_positive / (true_positive + false_positive) if true_positive + false_positive else 1.0
    )
    recall = (
        true_positive / (true_positive + false_negative) if true_positive + false_negative else 1.0
    )
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    exact = sum(expected == predicted for expected, predicted in pairs) / len(pairs)
    return {
        "micro_precision": _round(precision),
        "micro_recall": _round(recall),
        "micro_f1": _round(f1),
        "exact_match": _round(exact),
    }


def _rank_metrics(expected: set[str], ranked: Sequence[str], cutoff: int) -> dict[str, float]:
    top = list(ranked[:cutoff])
    hits = [1 if item in expected else 0 for item in top]
    precision = sum(hits) / cutoff
    recall = sum(hits) / len(expected) if expected else 1.0
    first = next((index for index, item in enumerate(ranked) if item in expected), None)
    reciprocal_rank = 0.0 if first is None else 1.0 / (first + 1)
    dcg = sum(hit / math.log2(index + 2) for index, hit in enumerate(hits))
    ideal = sum(1 / math.log2(index + 2) for index in range(min(len(expected), cutoff)))
    return {
        "precision_at_k": _round(precision),
        "recall_at_k": _round(recall),
        "mrr": _round(reciprocal_rank),
        "ndcg_at_k": _round(dcg / ideal if ideal else 1.0),
    }


def _mean_metrics(items: Sequence[Mapping[str, float]]) -> dict[str, float]:
    keys = sorted({key for item in items for key in item})
    return {key: _round(statistics.fmean(item[key] for item in items)) for key in keys}


def _case_counts(cases: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    return {
        "total": len(cases),
        "success": sum(case["expected_behavior"] == "success" for case in cases),
        "failure": sum(case["expected_behavior"] == "failure" for case in cases),
    }


def _error_slices(case_results: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for result in case_results:
        grouped[str(result["slice"])].append(result)
    slices: list[dict[str, Any]] = []
    for name, items in sorted(grouped.items()):
        errors = sum(bool(item["error"]) for item in items)
        metric_items = [item["metrics"] for item in items if item.get("metrics")]
        slices.append(
            {
                "slice": name,
                "cases": len(items),
                "errors": errors,
                "error_rate": _round(errors / len(items)),
                "metrics": _mean_metrics(metric_items) if metric_items else {},
            }
        )
    return slices


def _measure(
    action: Callable[[], dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, float]]:
    tracemalloc.start()
    wall_start = time.perf_counter_ns()
    cpu_start = time.process_time_ns()
    try:
        result = action()
        current, peak = tracemalloc.get_traced_memory()
    finally:
        wall_end = time.perf_counter_ns()
        cpu_end = time.process_time_ns()
        tracemalloc.stop()
    measurement = {
        "wall_time_ms": _round((wall_end - wall_start) / 1_000_000),
        "process_cpu_ms": _round((cpu_end - cpu_start) / 1_000_000),
        "peak_python_kib": _round(peak / 1024),
        "retained_python_kib": _round(current / 1024),
    }
    return result, measurement


def _expected_labels(fields: Mapping[str, Any]) -> set[str]:
    labels: set[str] = set()
    for field, value in fields.items():
        if isinstance(value, list):
            labels.update(f"{field.upper()}={item}" for item in value)
        elif value is not None:
            labels.add(f"{field.upper()}={value}")
    return labels


def _evaluate_extraction(cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    extract_metadata, _, _, _ = _backend_imports()
    pairs: list[tuple[set[str], set[str]]] = []
    case_results: list[dict[str, Any]] = []
    for case in cases:
        results = extract_metadata(str(case["text"]), int(case.get("page_count", 0)))
        actual: dict[str, Any] = {}
        for result in results:
            actual[result.field.lower()] = (
                list(result.keywords) if result.keywords is not None else result.value
            )
        expected = _expected_labels(case["expected"])
        predicted = _expected_labels(actual)
        pairs.append((expected, predicted))
        metrics = _set_metrics([(expected, predicted)])
        case_results.append(
            {
                "id": case["id"],
                "slice": case["slice"],
                "error": expected != predicted,
                "metrics": metrics,
            }
        )
    return {
        "aggregate_metrics": _set_metrics(pairs),
        "error_slices": _error_slices(case_results),
        "error_case_ids": [item["id"] for item in case_results if item["error"]],
    }


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


def _evaluate_retrieval(cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    _, HashingEmbedder, _, production_ranking = _backend_imports()
    embedder = HashingEmbedder()
    case_results: list[dict[str, Any]] = []
    for case in cases:
        candidates = list(case["candidates"])
        texts = [str(case["query"]), *(str(item["text"]) for item in candidates)]
        vectors = embedder.embed(texts)
        ranked = [
            item[1]["id"]
            for item in sorted(
                zip(vectors[1:], candidates, strict=True),
                key=lambda item: (
                    -round(
                        production_ranking.hybrid_score(
                            text_rank=float(item[1]["text_rank"]),
                            fuzzy_rank=float(item[1]["fuzzy_rank"]),
                            query_vector=vectors[0],
                            embedding=item[0],
                        ).total,
                        8,
                    ),
                    str(item[1]["id"]),
                ),
            )
        ]
        expected = set(case["relevant"])
        metrics = _rank_metrics(expected, ranked, int(case["cutoff"]))
        case_results.append(
            {
                "id": case["id"],
                "slice": case["slice"],
                "error": metrics["recall_at_k"] < 1.0,
                "metrics": metrics,
            }
        )
    return {
        "aggregate_metrics": _mean_metrics([item["metrics"] for item in case_results]),
        "error_slices": _error_slices(case_results),
        "error_case_ids": [item["id"] for item in case_results if item["error"]],
    }


@dataclass(frozen=True, slots=True)
class _EvaluationChunk:
    id: Any
    processing_run_id: Any
    submission_version_id: Any
    ordinal: int
    text: str
    text_sha256: str
    source_kind: str
    page_number: int
    start_offset: int
    end_offset: int


def _chunk(case_id: str, item_id: str, text: str, ordinal: int) -> _EvaluationChunk:
    return _EvaluationChunk(
        id=uuid5(NAMESPACE_URL, f"rm090/{case_id}/chunk/{item_id}"),
        processing_run_id=uuid5(NAMESPACE_URL, f"rm090/{case_id}/run/{item_id}"),
        submission_version_id=uuid5(NAMESPACE_URL, f"rm090/{case_id}/version/{item_id}"),
        ordinal=ordinal,
        text=text,
        text_sha256=hashlib.sha256(text.encode()).hexdigest(),
        source_kind="pdf_page",
        page_number=1,
        start_offset=0,
        end_offset=len(text),
    )


def _evaluate_similarity(cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    _, HashingEmbedder, _, production_ranking = _backend_imports()
    production_evidence = _similarity_evidence_import()
    embedder = HashingEmbedder()
    case_results: list[dict[str, Any]] = []
    for case in cases:
        target = _chunk(str(case["id"]), "target", str(case["query"]), 0)
        sources = [
            _chunk(str(case["id"]), str(item["id"]), str(item["text"]), index)
            for index, item in enumerate(case["candidates"])
        ]
        approved_hashes = frozenset(
            source.text_sha256
            for source, item in zip(sources, case["candidates"], strict=True)
            if item.get("excluded", False)
        )
        kept_targets, target_exclusions = production_ranking.exclude_approved_template_chunks(
            [target], approved_hashes
        )
        kept_sources, source_exclusions = production_ranking.exclude_approved_template_chunks(
            sources, approved_hashes
        )
        chunks = [*kept_targets, *kept_sources]
        vectors = dict(
            zip(
                (item.id for item in chunks),
                embedder.embed([item.text for item in chunks]),
                strict=True,
            )
        )
        compared = production_ranking.rank_chunk_vectors(
            [production_ranking.ChunkVector(item, vectors[item.id]) for item in kept_targets],
            [production_ranking.ChunkVector(item, vectors[item.id]) for item in kept_sources],
            limit=len(kept_targets) * len(kept_sources),
        )
        match_evidence = production_evidence.materialize_similarity_evidence(compared)
        names = {
            source.submission_version_id: item["id"]
            for source, item in zip(sources, case["candidates"], strict=True)
        }
        ranked = [names[item.source.submission_version_id] for item in compared]
        expected = set(case["relevant"])
        metrics = _rank_metrics(expected, ranked, int(case["cutoff"]))
        expected_exclusions = sum(item.get("excluded", False) for item in case["candidates"])
        metrics["template_exclusion_accuracy"] = float(
            target_exclusions + source_exclusions == expected_exclusions
        )
        top = match_evidence[: int(case["cutoff"])]
        metrics["span_accuracy"] = _round(
            statistics.fmean(
                float(
                    int(item.target_coordinates["end_offset"] or 0)
                    - int(item.target_coordinates["start_offset"] or 0)
                    == len(item.target_excerpt)
                    and int(item.source_coordinates["end_offset"] or 0)
                    - int(item.source_coordinates["start_offset"] or 0)
                    == len(item.source_excerpt)
                )
                for item in top
            )
            if top
            else 0.0
        )
        metrics["aggregation_accuracy"] = float(
            len(match_evidence) == len(kept_targets) * len(kept_sources)
            and [item.ordinal for item in match_evidence] == list(range(1, len(match_evidence) + 1))
        )
        case_results.append(
            {
                "id": case["id"],
                "slice": case["slice"],
                "error": metrics["recall_at_k"] < 1.0,
                "metrics": metrics,
            }
        )
    return {
        "aggregate_metrics": _mean_metrics([item["metrics"] for item in case_results]),
        "error_slices": _error_slices(case_results),
        "error_case_ids": [item["id"] for item in case_results if item["error"]],
    }


def _evaluate_overlap(cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    _, HashingEmbedder, evidence, _ = _backend_imports()
    embedder = HashingEmbedder()
    case_results: list[dict[str, Any]] = []
    for case in cases:
        query = case["query"]
        candidates = list(case["candidates"])
        topic_texts = [
            evidence.topic_text(query["title"], query["abstract"]),
            *(evidence.topic_text(item["title"], item["abstract"]) for item in candidates),
        ]
        method_texts = [query["method"], *(item["method"] for item in candidates)]
        topic_vectors = embedder.embed(topic_texts)
        method_vectors = embedder.embed(method_texts)
        ids: dict[Any, str] = {}
        ranked_candidates = []
        for index, item in enumerate(candidates, start=1):
            candidate_id = uuid5(NAMESPACE_URL, f"rm090/{case['id']}/{item['id']}")
            ids[candidate_id] = item["id"]
            _, keyword_score = evidence.keyword_overlap(query["keywords"], item["keywords"])
            ranked_candidates.append(
                evidence.Candidate(
                    version_id=candidate_id,
                    proposal_id=candidate_id,
                    saved_at=datetime(2026, 10, 3, tzinfo=UTC),
                    topic_similarity=evidence.similarity(
                        _cosine(topic_vectors[0], topic_vectors[index])
                    ),
                    method_similarity=evidence.similarity(
                        _cosine(method_vectors[0], method_vectors[index])
                    ),
                    keyword_overlap=keyword_score,
                )
            )
        ranked = [ids[item.version_id] for item in evidence.rank(ranked_candidates, limit=len(ids))]
        expected = set(case["relevant"])
        metrics = _rank_metrics(expected, ranked, int(case["cutoff"]))
        case_results.append(
            {
                "id": case["id"],
                "slice": case["slice"],
                "error": metrics["recall_at_k"] < 1.0,
                "metrics": metrics,
            }
        )
    return {
        "aggregate_metrics": _mean_metrics([item["metrics"] for item in case_results]),
        "error_slices": _error_slices(case_results),
        "error_case_ids": [item["id"] for item in case_results if item["error"]],
    }


def _evaluate_classification(cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    pairs: list[tuple[set[str], set[str]]] = []
    case_results: list[dict[str, Any]] = []
    for case in cases:
        expected = set(case["expected_labels"])
        predicted = set(case["observed_labels"])
        pairs.append((expected, predicted))
        metrics = _set_metrics([(expected, predicted)])
        case_results.append(
            {
                "id": case["id"],
                "slice": case["slice"],
                "error": expected != predicted,
                "metrics": metrics,
            }
        )
    aggregate = _set_metrics(pairs)
    labels = sorted({label for expected, predicted in pairs for label in expected | predicted})
    confusion_matrix: dict[str, dict[str, int]] = {}
    label_f1: list[float] = []
    for label in labels:
        true_positive = sum(
            label in expected and label in predicted for expected, predicted in pairs
        )
        false_positive = sum(
            label not in expected and label in predicted for expected, predicted in pairs
        )
        false_negative = sum(
            label in expected and label not in predicted for expected, predicted in pairs
        )
        true_negative = sum(
            label not in expected and label not in predicted for expected, predicted in pairs
        )
        confusion_matrix[label] = {
            "true_positive": true_positive,
            "false_positive": false_positive,
            "false_negative": false_negative,
            "true_negative": true_negative,
        }
        denominator = 2 * true_positive + false_positive + false_negative
        label_f1.append(2 * true_positive / denominator if denominator else 0.0)
    aggregate["macro_f1"] = _round(statistics.fmean(label_f1))
    return {
        "aggregate_metrics": aggregate,
        "confusion_matrix": confusion_matrix,
        "error_slices": _error_slices(case_results),
        "error_case_ids": [item["id"] for item in case_results if item["error"]],
    }


def _evaluate_explanation(cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    dimensions = sorted({key for case in cases for key in case["judgments"]})
    aggregate = {
        f"{dimension}_rate": _round(
            statistics.fmean(float(case["judgments"][dimension]) for case in cases)
        )
        for dimension in dimensions
    }
    scores = [
        statistics.fmean(float(value) for value in case["judgments"].values()) for case in cases
    ]
    aggregate["usefulness"] = _round(statistics.fmean(scores))
    case_results = [
        {
            "id": case["id"],
            "slice": case["slice"],
            "error": score < 0.75,
            "metrics": {"usefulness": _round(score)},
        }
        for case, score in zip(cases, scores, strict=True)
    ]
    return {
        "aggregate_metrics": aggregate,
        "error_slices": _error_slices(case_results),
        "error_case_ids": [item["id"] for item in case_results if item["error"]],
    }


def _revision() -> str:
    try:
        value = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unavailable"
    try:
        dirty = bool(
            subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=ROOT,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
        )
    except (OSError, subprocess.CalledProcessError):
        dirty = True
    return f"{value}+dirty" if dirty else value


def _environment() -> dict[str, Any]:
    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "operating_system": platform.platform(),
        "machine": platform.machine() or "unknown",
        "logical_cpu_count": os.cpu_count(),
        "measurement": {
            "latency": "single-process wall clock and process CPU time; one warm-up-free run",
            "memory": "peak and retained Python allocations from tracemalloc; not process RSS",
        },
    }


def evaluate_manifest(
    manifest_source: Path | Mapping[str, Any],
    configuration_source: Path | Mapping[str, Any],
    *,
    code_revision: str | None = None,
    command: str,
    command_argv: Sequence[str] | None = None,
) -> dict[str, Any]:
    manifest = load_json(manifest_source)
    configuration = load_json(configuration_source)
    _validate(manifest, configuration)
    dataset = manifest["dataset"]
    dataset_evidence = {
        "id": dataset["id"],
        "version": dataset["version"],
        "sha256": _digest(manifest),
    }
    configuration_evidence = {
        "id": configuration["id"],
        "version": configuration["version"],
        "sha256": _digest(configuration),
    }
    revision = code_revision or _revision()
    evaluators: dict[str, Callable[[Sequence[Mapping[str, Any]]], dict[str, Any]]] = {
        "extraction": _evaluate_extraction,
        "retrieval": _evaluate_retrieval,
        "overlap": _evaluate_overlap,
        "similarity": _evaluate_similarity,
        "classification": _evaluate_classification,
        "explanation": _evaluate_explanation,
    }
    results: dict[str, Any] = {}
    for name in CAPABILITIES:
        cases = manifest["capabilities"][name]["cases"]
        evaluated, measurement = _measure(lambda name=name, cases=cases: evaluators[name](cases))
        evaluated.update(
            {
                "cases": _case_counts(cases),
                "measurement": measurement,
                "implementation": configuration["capabilities"][name],
                "evidence": {
                    "dataset": dataset_evidence,
                    "configuration": configuration_evidence,
                    "code_revision": revision,
                    "command": command,
                    "command_argv": list(command_argv) if command_argv is not None else None,
                },
            }
        )
        results[name] = evaluated

    regressions: list[dict[str, Any]] = []
    for capability, floors in configuration["regression_floors"].items():
        metrics = results[capability]["aggregate_metrics"]
        for metric, floor in floors.items():
            value = metrics.get(metric)
            if value is None:
                raise EvaluationDataError(f"unknown regression metric: {capability}.{metric}")
            if float(value) < float(floor):
                regressions.append(
                    {
                        "capability": capability,
                        "metric": metric,
                        "observed": value,
                        "floor": floor,
                    }
                )
    return {
        "schema_version": 1,
        "suite": "researchmap-intelligence-evaluation",
        "passed": not regressions,
        "threshold_policy": THRESHOLD_POLICY,
        "dataset": {**dataset_evidence, "metadata": dataset},
        "configuration": configuration_evidence,
        "code_revision": revision,
        "command": command,
        "command_argv": list(command_argv) if command_argv is not None else None,
        "environment": _environment(),
        "capabilities": results,
        "regressions": regressions,
    }


def write_report(report: Mapping[str, Any], output: Path | None = None) -> str:
    encoded = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(encoded, encoding="utf-8")
    return encoded


def replayable_command(argv: Sequence[str]) -> str:
    values = [str(value) for value in argv]
    return subprocess.list2cmdline(values) if os.name == "nt" else shlex.join(values)


def reject_input_output_aliases(output: Path | None, inputs: Sequence[Path]) -> None:
    if output is None:
        return
    resolved_output = output.resolve(strict=False)
    for source in inputs:
        resolved_source = source.resolve(strict=False)
        aliases = resolved_output == resolved_source
        if not aliases and output.exists() and source.exists():
            try:
                aliases = os.path.samefile(output, source)
            except OSError:
                aliases = False
        if aliases:
            raise EvaluationDataError(f"report output must not alias evaluation input: {source}")


__all__ = [
    "CAPABILITIES",
    "EvaluationDataError",
    "evaluate_manifest",
    "load_json",
    "reject_input_output_aliases",
    "replayable_command",
    "write_report",
]
