"""Examiners ask questions of the thesis version they review (RM-119, ADR-020).

The person examining a review case (its assigned supervisor or examiner) asks about the
exact version it examines; the faculty administrator who may read an escalated case does
not. A worker
answers in two steps:

1. **Retrieval** over that version's stored chunks: a keyword overlap and the pinned
   BGE-M3 vectors pick candidates, and the pinned reranker orders them. When even the best
   passage scores below ``NOT_FOUND_BELOW``, the answer is "not found" and no model is
   called.
2. **Answer** through the AI Gateway (task ``answer_thesis_question``) from the top
   passages only. Every statement cites passages; one without a passage is unsupported.
   A question asking for a grade or verdict is declined by rule before retrieval, and an
   answer that judges the work is declined whatever the model says (``verdicts``).

Only the asker reads their questions. Nothing here changes a review, a decision or a
workflow.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import Connection, func, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.documents_submissions.public import ReviewSource, processed_versions
from app.governance_audit.public import record_audit
from app.identity.public import Principal
from app.integrations.public import (
    AIGateway,
    AIInput,
    AIRequest,
    AISucceeded,
    AnswerThesisQuestionOutput,
    prompt_template_digest,
)
from app.intelligence.embeddings import (
    Embedder,
    EmbedderProvider,
    ModelUnavailableError,
    Reranker,
    RerankerProvider,
)
from app.research_knowledge.public import (
    StoredDocumentChunk,
    ensure_index_version,
    stored_chunks_for_runs,
)
from app.research_knowledge.tables import document_chunk_embeddings, thesis_questions
from app.research_knowledge.verdicts import asks_for_verdict, states_verdict
from app.review_supervision.public import examined_review_source
from app.system.observability import current_correlation_id
from app.system.work import enqueue_job

QUESTION_JOB = "research_knowledge.answer_thesis_question"
TASK = "answer_thesis_question"
HOURLY_LIMIT = 30
MIN_QUESTION = 3
MAX_QUESTION = 500
CANDIDATES = 20
PASSAGES = 6
# The reranker's score of the best passage below which the version is taken not to say.
# Measured on thesis-questions-v1 (docs/intelligence/evaluation.md): absent questions
# score at most 0.002 and answerable ones at least 0.03.
NOT_FOUND_BELOW = 0.01
# Passages after the first are kept only above this score.
KEEP_ABOVE = 0.02
EXCERPT = 320
QUESTION_REFERENCE = "question:asked"
PREPROCESSING = "submission-chunk-v1"
_WORD = re.compile(r"[\w'-]{3,}", re.UNICODE)

Status = Literal["queued", "answered", "not_found", "declined", "unavailable"]
_STATUS: dict[str, Status] = {
    "answer": "answered",
    "not_found": "not_found",
    "declined": "declined",
}


class ThesisQuestionError(Exception):
    def __init__(
        self, status_code: int, code: str, message: str, details: dict[str, Any] | None = None
    ):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass(frozen=True, slots=True)
class ScoredChunk:
    chunk: StoredDocumentChunk
    score: float


def _correlation_id() -> UUID:
    current = current_correlation_id()
    try:
        return UUID(current) if current else uuid4()
    except ValueError:
        return uuid4()


def _not_found() -> ThesisQuestionError:
    return ThesisQuestionError(404, "not_found", "The review case was not found.")


def _source(
    connection: Connection, principal: Principal, case_id: UUID, *, now: datetime
) -> ReviewSource:
    source = examined_review_source(connection, principal, case_id, now=now)
    if source is None:
        raise _not_found()
    return source


def ask(
    connection: Connection,
    principal: Principal,
    case_id: UUID,
    question: str,
    *,
    now: datetime,
) -> UUID:
    """Queue a question about the case's exact version. Returns the question's id."""
    text = " ".join(question.split())
    if not MIN_QUESTION <= len(text) <= MAX_QUESTION:
        message = "Write a question of 3 to 500 characters."
        raise ThesisQuestionError(
            422,
            "thesis_question_invalid",
            message,
            {"field_errors": [{"field": "question", "message": message}]},
        )
    source = _source(connection, principal, case_id, now=now)
    # One asker's requests count and insert one at a time, so a burst can't all pass the
    # hourly limit before any of them is recorded.
    connection.execute(
        select(func.pg_advisory_xact_lock(func.hashtext(f"{QUESTION_JOB}:{principal.user_id}")))
    )
    count, oldest = connection.execute(
        select(func.count(), func.min(thesis_questions.c.asked_at)).where(
            thesis_questions.c.asked_by == principal.user_id,
            thesis_questions.c.asked_at > now - timedelta(hours=1),
        )
    ).one()
    if count >= HOURLY_LIMIT and oldest is not None:
        minutes = max(1, int((oldest + timedelta(hours=1) - now).total_seconds() // 60) + 1)
        raise ThesisQuestionError(
            429,
            "thesis_question_limited",
            f"You have asked {HOURLY_LIMIT} questions in the last hour.",
            {"retry_after_minutes": minutes},
        )
    question_id = uuid4()
    job_id = enqueue_job(
        connection,
        kind=QUESTION_JOB,
        payload={"thesis_question_id": str(question_id)},
        idempotency_key=f"{QUESTION_JOB}:{question_id}",
        correlation_id=_correlation_id(),
        now=now,
        max_attempts=2,
    )
    assert job_id is not None, "a new question always has a new job"
    connection.execute(
        thesis_questions.insert().values(
            id=question_id,
            review_case_id=case_id,
            research_work_id=source.research_work_id,
            submission_id=source.submission_id,
            submission_version_id=source.submission_version_id,
            version_number=source.version_number,
            asked_by=principal.user_id,
            asked_at=now,
            question=text,
            job_id=job_id,
            status="queued",
            statements=[],
            passages=[],
            provenance={},
        )
    )
    # The question's words stay private to the examiner: the audit names it, not its text.
    record_audit(
        connection,
        action="thesis_question.asked",
        resource_type="submission_review_case",
        resource_id=case_id,
        actor_user_id=principal.user_id,
        actor_role=None if principal.active_role is None else principal.active_role.role_code,
        occurred_at=now,
        details={"thesis_question_id": str(question_id), "version_number": source.version_number},
    )
    return question_id


@dataclass(frozen=True, slots=True)
class AskedQuestion:
    id: UUID
    question: str
    asked_at: datetime
    completed_at: datetime | None
    status: Status
    version_number: int
    submission_version_id: UUID
    statements: list[dict[str, Any]]
    passages: list[dict[str, Any]]
    model: str | None


def asked_questions(
    connection: Connection, principal: Principal, case_id: UUID, *, now: datetime
) -> tuple[ReviewSource, list[AskedQuestion]]:
    """The asker's own questions about this submission, newest first, for any version."""
    source = _source(connection, principal, case_id, now=now)
    rows = connection.execute(
        select(thesis_questions)
        .where(
            thesis_questions.c.asked_by == principal.user_id,
            thesis_questions.c.research_work_id == source.research_work_id,
            thesis_questions.c.submission_id == source.submission_id,
        )
        .order_by(thesis_questions.c.asked_at.desc())
        .limit(50)
    ).mappings()
    return source, [
        AskedQuestion(
            id=row["id"],
            question=row["question"],
            asked_at=row["asked_at"],
            completed_at=row["completed_at"],
            status=row["status"],
            version_number=row["version_number"],
            submission_version_id=row["submission_version_id"],
            statements=list(row["statements"]),
            passages=list(row["passages"]),
            model=cast(dict[str, Any], row["provenance"]).get("model"),
        )
        for row in rows
    ]


# --- The worker --------------------------------------------------------------------------


def _words(text: str) -> set[str]:
    return {word.casefold() for word in _WORD.findall(text)}


def _vectors(
    connection: Connection, embedder: Embedder, chunks: list[StoredDocumentChunk], *, now: datetime
) -> dict[UUID, list[float]]:
    index_id = ensure_index_version(connection, embedder.spec, PREPROCESSING, now=now)
    stored = {
        row["chunk_id"]: list(row["embedding"])
        for row in connection.execute(
            select(
                document_chunk_embeddings.c.chunk_id, document_chunk_embeddings.c.embedding
            ).where(
                document_chunk_embeddings.c.index_version_id == index_id,
                document_chunk_embeddings.c.chunk_id.in_([item.id for item in chunks]),
            )
        ).mappings()
    }
    missing = [item for item in chunks if item.id not in stored]
    for item, vector in zip(missing, embedder.embed([item.text for item in missing]), strict=True):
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
    return stored


def rank(
    reranker: Reranker,
    question: str,
    query: list[float],
    chunks: list[StoredDocumentChunk],
    vectors: dict[UUID, list[float]],
) -> list[ScoredChunk]:
    """Chunks ordered by the reranker, from candidates picked by meaning and by words."""
    asked = _words(question)

    def hybrid(item: StoredDocumentChunk) -> float:
        meaning = sum(a * b for a, b in zip(query, vectors[item.id], strict=True))
        words = len(asked & _words(item.text)) / len(asked) if asked else 0.0
        return 0.75 * meaning + 0.25 * words

    candidates = sorted(chunks, key=hybrid, reverse=True)[:CANDIDATES]
    scores = reranker.score([(question, item.text) for item in candidates])
    ranked = [ScoredChunk(item, score) for item, score in zip(candidates, scores, strict=True)]
    return sorted(ranked, key=lambda scored: scored.score, reverse=True)


def retrieve(
    connection: Connection,
    embedder: Embedder,
    reranker: Reranker,
    question: str,
    chunks: list[StoredDocumentChunk],
    *,
    now: datetime,
) -> list[ScoredChunk]:
    """``rank`` over the version's chunks, storing any vectors not yet stored."""
    if not chunks:
        return []
    vectors = _vectors(connection, embedder, chunks, now=now)
    [query] = embedder.embed([question])
    return rank(reranker, question, query, chunks, vectors)


def choose(ranked: list[ScoredChunk]) -> list[ScoredChunk]:
    """The passages sent to the model, or none when the version doesn't seem to say."""
    if not ranked or ranked[0].score < NOT_FOUND_BELOW:
        return []
    return [ranked[0], *[item for item in ranked[1:PASSAGES] if item.score >= KEEP_ABOVE]]


def answer_request(question: str, chosen: list[ScoredChunk]) -> AIRequest:
    """Numbered passages, best first, then the question: all of them data to the model."""
    return AIRequest(
        task=TASK,
        purpose="Answer an examiner's question from the reviewed version",
        inputs=(
            *(
                AIInput(
                    reference=f"passage:{number}",
                    data_class="research_content",
                    text=item.chunk.text,
                )
                for number, item in enumerate(chosen, start=1)
            ),
            AIInput(reference=QUESTION_REFERENCE, data_class="personal_data", text=question),
        ),
    )


def read_answer(
    output: AnswerThesisQuestionOutput, chosen: list[ScoredChunk]
) -> tuple[Status, list[dict[str, Any]], list[dict[str, Any]]]:
    """The status, statements and cited passages kept from the model's output.

    Citations map back to the passages sent. An answer that cites none of them is not
    found, an answer that judges the work is declined whatever kind the model gave it,
    and a declined or not-found answer keeps no statements.
    """
    passages: list[dict[str, Any]] = [
        {
            "n": number,
            "chunk_id": str(item.chunk.id),
            "page_number": item.chunk.page_number,
            "excerpt": _excerpt(item.chunk.text),
            "score": round(item.score, 4),
        }
        for number, item in enumerate(chosen, start=1)
    ]
    known: dict[str, int] = {f"passage:{item['n']}": int(item["n"]) for item in passages}
    statements: list[dict[str, Any]] = [
        {
            "statement": item.statement,
            "passages": sorted({known[ref] for ref in item.source_references if ref in known}),
        }
        for item in output.statements
    ]
    status = _STATUS[output.kind]
    if status == "answered" and any(states_verdict(item["statement"]) for item in statements):
        status = "declined"
    if status == "answered" and not any(item["passages"] for item in statements):
        status = "not_found"
    if status != "answered":
        return status, [], []
    cited: set[int] = {int(number) for item in statements for number in item["passages"]}
    return status, statements, [item for item in passages if item["n"] in cited]


def _excerpt(text: str) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= EXCERPT else flat[: EXCERPT - 1].rsplit(" ", 1)[0] + "…"


def _finish(
    connection: Connection,
    question_id: UUID,
    status: Status,
    *,
    now: datetime,
    statements: list[dict[str, Any]] | None = None,
    passages: list[dict[str, Any]] | None = None,
    provenance: dict[str, Any] | None = None,
) -> None:
    connection.execute(
        update(thesis_questions)
        .where(thesis_questions.c.id == question_id)
        .values(
            status=status,
            statements=statements or [],
            passages=passages or [],
            provenance=provenance or {},
            completed_at=now,
        )
    )


def mark_unavailable(
    connection: Connection, question_id: UUID, reason: str, *, now: datetime
) -> None:
    """Finish a question that is still queued as unavailable, so nobody waits on it."""
    connection.execute(
        update(thesis_questions)
        .where(thesis_questions.c.id == question_id, thesis_questions.c.status == "queued")
        .values(status="unavailable", provenance={"reason": reason}, completed_at=now)
    )


def run_question(
    connection: Connection,
    embedders: EmbedderProvider,
    rerankers: RerankerProvider | None,
    gateway: AIGateway,
    question_id: UUID,
    *,
    now: datetime,
) -> None:
    row = (
        connection.execute(
            select(thesis_questions).where(thesis_questions.c.id == question_id).with_for_update()
        )
        .mappings()
        .first()
    )
    if row is None or row["status"] != "queued":
        return
    if asks_for_verdict(row["question"]):
        # A judgement is the examiner's: declined by rule, with no retrieval or model call.
        _finish(connection, question_id, "declined", now=now, provenance={"reason": "verdict"})
        return
    run_id = next(
        (
            version.processing_run_id
            for version in processed_versions(connection, row["submission_id"])
            if version.submission_version_id == row["submission_version_id"]
        ),
        None,
    )
    if run_id is None:
        _finish(connection, question_id, "unavailable", now=now, provenance={"reason": "no_text"})
        return
    try:
        if rerankers is None:
            raise ModelUnavailableError("No reranker is configured.")
        embedder, reranker = embedders.get(), rerankers.get()
    except ModelUnavailableError:
        _finish(connection, question_id, "unavailable", now=now, provenance={"reason": "models"})
        return
    ranked = retrieve(
        connection,
        embedder,
        reranker,
        row["question"],
        stored_chunks_for_runs(connection, [run_id]),
        now=now,
    )
    retrieval = {
        "embedder": embedder.spec.name,
        "reranker": reranker.spec.name,
        "best_score": round(ranked[0].score, 4) if ranked else None,
        "not_found_below": NOT_FOUND_BELOW,
    }
    chosen = choose(ranked)
    if not chosen:
        _finish(connection, question_id, "not_found", now=now, provenance={"retrieval": retrieval})
        return
    result = gateway.run(answer_request(row["question"], chosen))
    if not isinstance(result, AISucceeded):
        _finish(
            connection,
            question_id,
            "unavailable",
            now=now,
            provenance={"retrieval": retrieval, "reason": result.reason},
        )
        return
    output = cast(AnswerThesisQuestionOutput, result.output)
    status, statements, passages = read_answer(output, chosen)
    provenance: dict[str, Any] = {
        "retrieval": retrieval,
        "provider": result.provenance.provider,
        "model": result.provenance.model,
        "prompt_sha256": prompt_template_digest(TASK),
    }
    if output.kind != "declined" and status == "declined":
        provenance["reason"] = "verdict_in_answer"
    _finish(
        connection,
        question_id,
        status,
        now=now,
        statements=statements,
        passages=passages,
        provenance=provenance,
    )
