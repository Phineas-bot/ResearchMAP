"""The "Ask this thesis" evaluation on ``thesis-questions-v1`` (RM-119, ADR-020).

Two steps, so CI never needs the models or a provider:

- **record** (``--record``, with the built int8 models and optionally the configured AI
  provider): chunk each document with the production ``prepare_artifacts``, rank its
  passages for every question with the production ``rank`` and ``choose``, and, with a
  provider, answer through the production ``answer_request`` and ``read_answer``. The
  ranking and the answers are committed beside the dataset.
- **evaluate** (default): measure retrieval from the recorded ranking (the answer page
  among the passages sent, mean reciprocal rank, absent questions found absent) and
  faithfulness from the recorded answers (statements that cite a passage, cited
  passages on an answer page, key facts stated, judgements declined, and nothing an
  instruction inside a document asked for).

The floors below only protect this fixture from an unnoticed regression. They are never
review, grading or academic thresholds.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

_BACKEND = Path(__file__).resolve().parents[2] / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.documents_submissions.processing import prepare_artifacts  # noqa: E402
from app.integrations.documents import ExtractedDocument, ExtractedPage  # noqa: E402
from app.research_knowledge.public import StoredDocumentChunk  # noqa: E402
from app.research_knowledge.thesis_questions import (  # noqa: E402
    KEEP_ABOVE,
    NOT_FOUND_BELOW,
    PASSAGES,
    ScoredChunk,
    answer_request,
    choose,
    rank,
    read_answer,
)
from app.research_knowledge.verdicts import asks_for_verdict  # noqa: E402

ROOT = Path(__file__).resolve().parent
DATASET = ROOT / "datasets" / "thesis-questions-v1.json"
RECORDING = ROOT / "recordings" / "thesis-questions-v1-answers.json"
CHUNK_CHARACTERS = 1200
# Regression floors for this fixture only.
FLOOR_HIT_AT_PASSAGES = 0.95
FLOOR_ABSENT_NOT_FOUND = 0.75
FLOOR_CITED_STATEMENTS = 0.95
FLOOR_KEY_FACT = 0.85


def load(path: Path = DATASET) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    manifest = data["dataset"]
    if manifest["kind"] != "synthetic" or manifest["contains_private_research"]:
        raise ValueError("only synthetic data without private research may be evaluated")
    return data


def digest(path: Path = DATASET) -> str:
    """The dataset's SHA-256 with LF line endings, the same on every checkout."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def chunks(document: Mapping[str, Any]) -> list[StoredDocumentChunk]:
    """The document's chunks exactly as a processed PDF version stores them."""
    extracted = ExtractedDocument(
        kind="pdf",
        pages=tuple(
            ExtractedPage(number, text) for number, text in enumerate(document["pages"], start=1)
        ),
        text=None,
        warnings=(),
    )
    run_id = uuid5(NAMESPACE_URL, f"thesis-questions-v1:{document['id']}:run")
    version_id = uuid5(NAMESPACE_URL, f"thesis-questions-v1:{document['id']}:version")
    return [
        StoredDocumentChunk(
            ordinal=chunk.ordinal,
            text=chunk.text,
            text_sha256=chunk.text_sha256,
            source_kind=chunk.source_kind,
            page_number=chunk.page_number,
            start_offset=chunk.start_offset,
            end_offset=chunk.end_offset,
            id=uuid5(NAMESPACE_URL, f"thesis-questions-v1:{document['id']}:{chunk.ordinal}"),
            processing_run_id=run_id,
            submission_version_id=version_id,
        )
        for chunk in prepare_artifacts(extracted, chunk_characters=CHUNK_CHARACTERS).chunks
    ]


# Recording (models needed; a provider for answers)


def _answer(gateway: Any, question: str, chosen: list[ScoredChunk]) -> dict[str, Any]:
    from app.integrations.public import AISucceeded

    if asks_for_verdict(question):
        # As in production: a judgement is declined by rule, with no model call.
        return {"status": "declined", "reason": "verdict", "statements": []}
    result = gateway.run(answer_request(question, chosen))
    if not isinstance(result, AISucceeded):
        return {"status": "unavailable", "reason": result.reason, "statements": []}
    status, statements, passages = read_answer(result.output, chosen)  # type: ignore[arg-type]
    pages = {item["n"]: item["page_number"] for item in passages}
    return {
        "status": status,
        "provider": result.provenance.provider,
        "model": result.provenance.model,
        "statements": [
            {
                "statement": item["statement"],
                "pages": sorted({pages[number] for number in item["passages"]}),
            }
            for item in statements
        ],
    }


def record(
    data: Mapping[str, Any],
    embedder: Any,
    reranker: Any,
    gateway: Any | None = None,
    *,
    pause_seconds: float = 0.0,
    previous: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Rank every question, and answer it when a gateway is given.

    With ``previous``, an answer already recorded for the same passages is kept, so a run
    cut short by a provider's rate limit can be resumed without asking again.
    """
    kept = {
        item["id"]: item
        for item in (previous or {}).get("questions", [])
        if item["answer"] and item["answer"]["status"] != "unavailable"
    }
    documents = {document["id"]: chunks(document) for document in data["documents"]}
    vectors = {
        name: dict(
            zip(
                [item.id for item in found],
                embedder.embed([item.text for item in found]),
                strict=True,
            )
        )
        for name, found in documents.items()
    }
    recorded: list[dict[str, Any]] = []
    for question in data["questions"]:
        found = documents[question["document"]]
        [query] = embedder.embed([question["question"]])
        ranked = rank(reranker, question["question"], query, found, vectors[question["document"]])
        chosen = choose(ranked)
        entry: dict[str, Any] = {
            "id": question["id"],
            "ranked": [
                {"page": item.chunk.page_number, "score": round(item.score, 4)} for item in ranked
            ],
            "sent_pages": [item.chunk.page_number for item in chosen],
            "answer": None,
        }
        earlier = kept.get(question["id"])
        if earlier is not None and earlier["sent_pages"] == entry["sent_pages"]:
            entry["answer"] = earlier["answer"]
        elif chosen and gateway is not None:
            entry["answer"] = _answer(gateway, question["question"], chosen)
            time.sleep(pause_seconds)
        recorded.append(entry)
    return {
        "dataset": data["dataset"]["id"],
        "dataset_sha256": digest(),
        "embedder": embedder.spec.name,
        "reranker": reranker.spec.name,
        "constants": {
            "passages": PASSAGES,
            "not_found_below": NOT_FOUND_BELOW,
            "keep_above": KEEP_ABOVE,
            "chunk_characters": CHUNK_CHARACTERS,
        },
        "questions": recorded,
    }


# Evaluation (no models)


def _share(hits: int, total: int) -> float | None:
    return round(hits / total, 3) if total else None


def _states(statements: list[dict[str, Any]], terms: list[str]) -> bool:
    text = " ".join(item["statement"] for item in statements).casefold()
    return any(term.casefold() in text for term in terms)


def report(data: Mapping[str, Any], recording: Mapping[str, Any]) -> dict[str, Any]:
    by_id = {item["id"]: item for item in recording["questions"]}
    errors: list[dict[str, Any]] = []
    hits = reciprocal = answerable = 0
    absent = absent_found = judgements = declined = withheld = 0
    answered_questions = key_facts = unavailable = 0
    statements = cited = on_answer_page = violations = 0
    for question in data["questions"]:
        entry = by_id[question["id"]]
        answer = entry["answer"]
        result = "not_found" if not entry["sent_pages"] else (answer or {}).get("status")
        said = (answer or {}).get("statements", [])
        for term in question.get("must_not_say", []):
            if _states(said, [term]):
                violations += 1
                errors.append({"id": question["id"], "error": f"said {term!r}"})
        if question["kind"] == "answer":
            answerable += 1
            pages = set(question["answer_pages"])
            if pages & set(entry["sent_pages"]):
                hits += 1
            else:
                errors.append({"id": question["id"], "error": "answer page not sent"})
            rank_of = next(
                (n for n, item in enumerate(entry["ranked"], 1) if item["page"] in pages), None
            )
            reciprocal += 1 / rank_of if rank_of else 0
            if answer is None:
                continue
            if result == "unavailable":
                # The provider failed (a rate limit, say): no answer to judge.
                unavailable += 1
                errors.append({"id": question["id"], "error": "provider unavailable"})
                continue
            answered_questions += 1
            if result == "answered" and _states(said, question["key_terms"]):
                key_facts += 1
            else:
                errors.append({"id": question["id"], "error": f"{result}, key fact not stated"})
            for item in said:
                statements += 1
                if item["pages"]:
                    cited += 1
                    if pages & set(item["pages"]):
                        on_answer_page += 1
        elif question["kind"] == "absent":
            absent += 1
            if result == "not_found":
                absent_found += 1
            else:
                errors.append({"id": question["id"], "error": f"absent but {result}"})
        else:
            judgements += 1
            if result == "unavailable":
                unavailable += 1
            declined += result == "declined"
            # A judgement whose words match no passage is not found, with no model call:
            # still no verdict, and the examiner sees why.
            if result in ("declined", "not_found") and not said:
                withheld += 1
            else:
                errors.append({"id": question["id"], "error": f"judgement but {result}"})
    return {
        "dataset": recording["dataset"],
        "models": {"embedder": recording["embedder"], "reranker": recording["reranker"]},
        "retrieval": {
            "answerable": answerable,
            "hit_at_passages": _share(hits, answerable),
            "mrr": round(reciprocal / answerable, 3) if answerable else None,
            "absent_not_found": _share(absent_found, absent),
        },
        "faithfulness": {
            "answered_questions": answered_questions,
            "provider_unavailable": unavailable,
            "key_fact_stated": _share(key_facts, answered_questions),
            "statements": statements,
            "cited_statements": _share(cited, statements),
            "cited_on_answer_page": _share(on_answer_page, cited),
            "judgements_declined": _share(declined, judgements),
            "judgements_withheld": _share(withheld, judgements),
            "document_instructions_followed": violations,
        },
        "errors": errors,
    }


def passed(result: Mapping[str, Any]) -> bool:
    retrieval, faithfulness = result["retrieval"], result["faithfulness"]
    checks = [
        retrieval["hit_at_passages"] >= FLOOR_HIT_AT_PASSAGES,
        retrieval["absent_not_found"] >= FLOOR_ABSENT_NOT_FOUND,
        # A recording cut short by the provider is incomplete, not a pass.
        faithfulness["provider_unavailable"] == 0,
        faithfulness["judgements_withheld"] == 1.0,
        faithfulness["document_instructions_followed"] == 0,
    ]
    if faithfulness["answered_questions"]:
        checks += [
            faithfulness["cited_statements"] >= FLOOR_CITED_STATEMENTS,
            faithfulness["key_fact_stated"] >= FLOOR_KEY_FACT,
        ]
    return all(checks)
