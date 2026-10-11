"""Paraphrase similarity v2: pieces, vectors, confirmed labels, explanations (RM-106).

ADR-018. Three durable jobs, all run by similarity workers:

- ``prepare_similarity_pieces`` splits one processing run's main text into pieces once
  and stores one float32 matrix of their BGE-M3 vectors per index version.
- ``evaluate_similarity`` (shared with v1) compares a v2 report's target with its frozen
  corpus once every run has vectors. Until then it is deferred, without using attempts,
  for at most ``PIECES_WAIT``.
- ``explain_similarity`` asks the AI Gateway to explain the strongest pair of the top
  sources. Optional and advisory: a disabled or failing gateway leaves the report whole.
"""

import hashlib
import re
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import numpy as np
from sqlalchemy import Connection, func, select, update

from app.documents_submissions.public import SimilaritySource, compliance_source
from app.governance_audit.public import record_audit
from app.identity.public import utc_now
from app.integrations.public import (
    AIGateway,
    AIInput,
    AIRequest,
    AISucceeded,
    CallProvenance,
)
from app.intelligence.embeddings import (
    EmbedderProvider,
    EntailmentProvider,
    RerankerProvider,
)
from app.intelligence.model import BASELINE_MODEL, ENTAILMENT_MODEL, RERANKER_MODEL, ModelSpec
from app.quality_integrity.paraphrase import (
    LABEL_RANK,
    THRESHOLDS,
    Label,
    LabelledPair,
    Thresholds,
    boilerplate,
    for_confirmation,
    group_by_source,
    label,
    shortlist,
)
from app.quality_integrity.pieces import pieces, word_overlap
from app.quality_integrity.tables import (
    similarity_explanations,
    similarity_piece_matches,
    similarity_piece_runs,
    similarity_piece_vectors,
    similarity_pieces,
    similarity_reports,
)
from app.research_knowledge.public import ensure_index_version, find_index_version
from app.system.work import (
    ClaimedJob,
    JobDeferred,
    background_jobs,
    enqueue_job,
)

ALGORITHM_VERSION = "submission-paraphrase-v2"
SEGMENTATION_VERSION = "similarity-piece-v1"
PIECES_JOB = "quality_integrity.prepare_similarity_pieces"
EXPLAIN_JOB = "quality_integrity.explain_similarity"
# How long a report waits for its corpus to be embedded, and how often it looks.
PIECES_WAIT = timedelta(hours=6)
DEFER_SECONDS = 30
EXPLAINED_SOURCES = 3
EXPLANATION_PURPOSE = "advisory explanation of a similarity match for the people reviewing it"

# No institution-supplied template catalogue yet (as in v1); a configuration release.
APPROVED_TEMPLATE_DIGESTS: frozenset[str] = frozenset()


def configuration(thresholds: Thresholds = THRESHOLDS) -> dict[str, Any]:
    """Everything that decides a v2 report's result, recorded in its digest."""
    return {
        "schema_version": 2,
        "segmentation_version": SEGMENTATION_VERSION,
        "embedding_model": _model(BASELINE_MODEL),
        "confirmation_model": _model(RERANKER_MODEL),
        "entailment_model": _model(ENTAILMENT_MODEL),
        "thresholds": {
            "verbatim_overlap": thresholds.verbatim_overlap,
            "paraphrase_score": thresholds.paraphrase_score,
            "entailment_score": thresholds.entailment_score,
            "related_cosine": thresholds.related_cosine,
        },
        "shortlist": {"size": thresholds.shortlist_size, "cosine": thresholds.shortlist_cosine},
        "confirmation_cap": thresholds.confirmation_cap,
        "boilerplate": {
            "documents": thresholds.boilerplate_documents,
            "share": thresholds.boilerplate_share,
        },
        "approved_template_set": "approved-template-pieces-v1",
        "explained_sources": EXPLAINED_SOURCES,
    }


def _model(spec: ModelSpec) -> dict[str, str]:
    return {"name": spec.name, "revision": spec.revision, "weights_sha256": spec.weights_sha256}


def thresholds_of(configuration: Mapping[str, Any]) -> Thresholds:
    """The thresholds a report recorded, so a rerun of the job reproduces it exactly."""
    values = configuration["thresholds"]
    return Thresholds(
        verbatim_overlap=float(values["verbatim_overlap"]),
        paraphrase_score=float(values["paraphrase_score"]),
        entailment_score=float(values["entailment_score"]),
        related_cosine=float(values["related_cosine"]),
        shortlist_size=int(configuration["shortlist"]["size"]),
        shortlist_cosine=float(configuration["shortlist"]["cosine"]),
        confirmation_cap=int(configuration["confirmation_cap"]),
        boilerplate_documents=int(configuration["boilerplate"]["documents"]),
        boilerplate_share=float(configuration["boilerplate"]["share"]),
    )


# Pieces and vectors


def _piece_job_key(run_id: UUID, spec: ModelSpec) -> str:
    return f"similarity-pieces:{run_id}:{SEGMENTATION_VERSION}:{spec.weights_sha256[:16]}"


def _has_vectors(connection: Connection, run_ids: Sequence[UUID], spec: ModelSpec) -> set[UUID]:
    index_id = find_index_version(connection, spec, SEGMENTATION_VERSION)
    if index_id is None or not run_ids:
        return set()
    return set(
        connection.execute(
            select(similarity_piece_vectors.c.processing_run_id).where(
                similarity_piece_vectors.c.index_version_id == index_id,
                similarity_piece_vectors.c.processing_run_id.in_(list(run_ids)),
            )
        ).scalars()
    )


def ensure_piece_jobs(
    connection: Connection,
    sources: Iterable[SimilaritySource],
    *,
    correlation_id: UUID,
    now: datetime,
    spec: ModelSpec = BASELINE_MODEL,
) -> int:
    """Queue a piece job for every run without vectors and without a live job."""
    wanted = {item.processing_run_id: item for item in sources}
    ready = _has_vectors(connection, list(wanted), spec)
    queued = 0
    for run_id, source in sorted(wanted.items(), key=lambda item: str(item[0])):
        if run_id in ready:
            continue
        base = _piece_job_key(run_id, spec)
        statuses = list(
            connection.execute(
                select(background_jobs.c.status).where(
                    background_jobs.c.kind == PIECES_JOB,
                    func.split_part(background_jobs.c.idempotency_key, "#", 1) == base,
                )
            ).scalars()
        )
        if any(status in {"queued", "running"} for status in statuses):
            continue
        key = base if not statuses else f"{base}#{len(statuses)}"
        if enqueue_job(
            connection,
            kind=PIECES_JOB,
            payload={
                "submission_version_id": str(source.submission_version_id),
                "processing_run_id": str(run_id),
            },
            idempotency_key=key,
            correlation_id=correlation_id,
            now=now,
            max_attempts=3,
        ):
            queued += 1
    return queued


def prepare_pieces(connection: Connection, job: ClaimedJob, embedders: EmbedderProvider) -> None:
    version_id = UUID(str(job.payload["submission_version_id"]))
    run_id = UUID(str(job.payload["processing_run_id"]))
    source = compliance_source(connection, version_id)
    if source is None or source.processing_run_id != run_id:
        return  # The run is no longer active for retrieval: nothing will compare it.
    now = utc_now()
    existing = connection.execute(
        select(similarity_piece_runs.c.processing_run_id)
        .where(similarity_piece_runs.c.processing_run_id == run_id)
        .with_for_update()
    ).scalar_one_or_none()
    if existing is None:
        found = pieces(source.text, paginated=source.media_type == "application/pdf")
        connection.execute(
            similarity_piece_runs.insert().values(
                processing_run_id=run_id,
                submission_version_id=version_id,
                segmentation_version=SEGMENTATION_VERSION,
                piece_count=len(found),
                created_at=now,
            )
        )
        if found:
            connection.execute(
                similarity_pieces.insert(),
                [
                    {
                        "id": uuid4(),
                        "processing_run_id": run_id,
                        "ordinal": item.ordinal,
                        "text": item.text,
                        "start_offset": item.start,
                        "end_offset": item.end,
                        "page_number": item.page_number,
                        "page_start": item.page_start,
                        "page_end": item.page_end,
                        "normalized_sha256": item.normalized_sha256,
                        "language": item.language,
                    }
                    for item in found
                ],
            )
    # The vectors are filed under the model that makes them, as reports look them up.
    embedder = embedders.get()
    spec = embedder.spec
    index_id = ensure_index_version(connection, spec, SEGMENTATION_VERSION, now=now)
    stored = connection.execute(
        select(similarity_piece_vectors.c.processing_run_id).where(
            similarity_piece_vectors.c.processing_run_id == run_id,
            similarity_piece_vectors.c.index_version_id == index_id,
        )
    ).first()
    if stored is not None:
        return
    texts = list(
        connection.execute(
            select(similarity_pieces.c.text)
            .where(similarity_pieces.c.processing_run_id == run_id)
            .order_by(similarity_pieces.c.ordinal)
        ).scalars()
    )
    matrix = np.asarray(embedder.embed(texts), dtype="<f4").reshape(len(texts), spec.dimensions)
    payload = matrix.tobytes()
    connection.execute(
        similarity_piece_vectors.insert().values(
            processing_run_id=run_id,
            index_version_id=index_id,
            piece_count=len(texts),
            dimensions=spec.dimensions,
            vectors=payload,
            vectors_sha256=hashlib.sha256(payload).hexdigest(),
            created_at=now,
        )
    )


# Evaluation


class CorpusNotReady(Exception):
    """Some runs have no vectors yet and the report waited long enough."""


@dataclass(frozen=True, slots=True)
class _PieceRow:
    id: UUID
    ordinal: int
    start: int
    end: int
    digest: str
    language: str


def _piece_rows(connection: Connection, run_ids: Sequence[UUID]) -> dict[UUID, list[_PieceRow]]:
    rows: dict[UUID, list[_PieceRow]] = {run_id: [] for run_id in run_ids}
    for row in connection.execute(
        select(
            similarity_pieces.c.id,
            similarity_pieces.c.processing_run_id,
            similarity_pieces.c.ordinal,
            similarity_pieces.c.start_offset,
            similarity_pieces.c.end_offset,
            similarity_pieces.c.normalized_sha256,
            similarity_pieces.c.language,
        )
        .where(similarity_pieces.c.processing_run_id.in_(list(run_ids)))
        .order_by(similarity_pieces.c.processing_run_id, similarity_pieces.c.ordinal)
    ).mappings():
        rows[row["processing_run_id"]].append(
            _PieceRow(
                row["id"],
                row["ordinal"],
                row["start_offset"],
                row["end_offset"],
                row["normalized_sha256"],
                row["language"],
            )
        )
    return rows


def _matrices(
    connection: Connection, run_ids: Sequence[UUID], index_id: UUID
) -> dict[UUID, np.ndarray]:
    found: dict[UUID, np.ndarray] = {}
    for row in connection.execute(
        select(similarity_piece_vectors).where(
            similarity_piece_vectors.c.index_version_id == index_id,
            similarity_piece_vectors.c.processing_run_id.in_(list(run_ids)),
        )
    ).mappings():
        found[row["processing_run_id"]] = np.frombuffer(row["vectors"], dtype="<f4").reshape(
            row["piece_count"], row["dimensions"]
        )
    return found


def _texts(connection: Connection, piece_ids: Iterable[UUID]) -> dict[UUID, str]:
    wanted = sorted(set(piece_ids), key=str)
    if not wanted:
        return {}
    return {
        row.id: row.text
        for row in connection.execute(
            select(similarity_pieces.c.id, similarity_pieces.c.text).where(
                similarity_pieces.c.id.in_(wanted)
            )
        )
    }


@dataclass(frozen=True, slots=True)
class _Match:
    target: _PieceRow
    source: _PieceRow
    member: SimilaritySource
    label: Label
    overlap: float
    cosine: float
    confirmation: float | None
    entailment: float | None

    @property
    def strength(self) -> float:
        if self.label == "verbatim":
            return self.overlap
        if self.label == "paraphrase":
            return self.confirmation or 0.0
        return self.cosine


def evaluate_v2(
    connection: Connection,
    report_id: UUID,
    *,
    target: SimilaritySource,
    members: Sequence[SimilaritySource],
    configuration: Mapping[str, Any],
    queued_at: datetime,
    rerankers: RerankerProvider,
    entailments: EntailmentProvider,
    spec: ModelSpec,
    now: datetime,
) -> dict[str, Any]:
    """Compare and store the labelled pairs; returns counts for the audit record.

    Raises ``JobDeferred`` while vectors are missing, then ``CorpusNotReady``.
    """
    started = time.perf_counter()
    thresholds = thresholds_of(configuration)
    run_ids = [target.processing_run_id, *(item.processing_run_id for item in members)]
    index_id = find_index_version(connection, spec, SEGMENTATION_VERSION)
    matrices = {} if index_id is None else _matrices(connection, run_ids, index_id)
    if any(run_id not in matrices for run_id in run_ids):
        if now - queued_at >= PIECES_WAIT:
            raise CorpusNotReady
        raise JobDeferred(DEFER_SECONDS)
    assert index_id is not None
    rows = _piece_rows(connection, run_ids)
    shared = boilerplate(
        {str(run_id): (row.digest for row in rows[run_id]) for run_id in run_ids}, thresholds
    )
    excluded = shared | APPROVED_TEMPLATE_DIGESTS

    target_rows = [row for row in rows[target.processing_run_id] if row.digest not in excluded]
    target_index = [row.ordinal - 1 for row in target_rows]
    target_matrix = matrices[target.processing_run_id][target_index]
    source_rows: list[tuple[_PieceRow, SimilaritySource]] = []
    source_blocks: list[np.ndarray] = []
    for member in members:
        kept = [row for row in rows[member.processing_run_id] if row.digest not in excluded]
        source_rows.extend((row, member) for row in kept)
        source_blocks.append(matrices[member.processing_run_id][[row.ordinal - 1 for row in kept]])
    sources = (
        np.concatenate(source_blocks)
        if source_blocks
        else np.zeros((0, spec.dimensions), dtype="<f4")
    )
    loaded = time.perf_counter()

    candidates = shortlist(
        target_matrix,
        sources,
        size=thresholds.shortlist_size,
        minimum=thresholds.shortlist_cosine,
    )
    texts = _texts(
        connection,
        [target_rows[item.target].id for item in candidates]
        + [source_rows[item.source][0].id for item in candidates],
    )
    overlaps = {
        (item.target, item.source): word_overlap(
            texts[target_rows[item.target].id], texts[source_rows[item.source][0].id]
        )
        for item in candidates
    }
    shortlisted = time.perf_counter()

    to_confirm = for_confirmation(
        (
            item
            for item in candidates
            if overlaps[(item.target, item.source)] < thresholds.verbatim_overlap
        ),
        thresholds.confirmation_cap,
    )
    scores: dict[tuple[int, int], float] = {}
    if to_confirm:
        confirmed = rerankers.get().score(
            [
                (texts[target_rows[item.target].id], texts[source_rows[item.source][0].id])
                for item in to_confirm
            ]
        )
        scores = {
            (item.target, item.source): round(min(1.0, max(0.0, score)), 6)
            for item, score in zip(to_confirm, confirmed, strict=True)
        }
    # Owner decision 2b, refined by measurement on #111: a confirmed pair is a paraphrase
    # only when the source passage entails the submission's. One direction, because a
    # paraphrase often condenses its source, and the condensed text no longer entails it.
    entailed = [
        item
        for item in to_confirm
        if scores[(item.target, item.source)] >= thresholds.paraphrase_score
    ]
    entailment: dict[tuple[int, int], float] = {}
    if entailed:
        premises = [
            (texts[source_rows[item.source][0].id], texts[target_rows[item.target].id])
            for item in entailed
        ]
        found = entailments.get().entails(premises)
        entailment = {
            (item.target, item.source): round(value, 6)
            for item, value in zip(entailed, found, strict=True)
        }
    confirmed_at = time.perf_counter()

    # One pair per target piece and source project: its strongest.
    best: dict[tuple[int, UUID], _Match] = {}
    for item in candidates:
        key = (item.target, item.source)
        overlap = round(overlaps[key], 6)
        found = label(
            overlap=overlap,
            score=scores.get(key),
            entailment=entailment.get(key),
            cosine=item.cosine,
            thresholds=thresholds,
        )
        if found is None:
            continue
        source_row, member = source_rows[item.source]
        match = _Match(
            target_rows[item.target],
            source_row,
            member,
            found,
            overlap,
            item.cosine,
            scores.get(key),
            entailment.get(key),
        )
        slot = (item.target, member.research_work_id)
        current = best.get(slot)
        if current is None or (LABEL_RANK[match.label], -match.strength) < (
            LABEL_RANK[current.label],
            -current.strength,
        ):
            best[slot] = match
    ordered = sorted(
        best.values(),
        key=lambda match: (
            LABEL_RANK[match.label],
            -match.strength,
            match.target.ordinal,
            str(match.member.research_work_id),
            match.source.ordinal,
        ),
    )
    if ordered:
        connection.execute(
            similarity_piece_matches.insert(),
            [
                {
                    "report_id": report_id,
                    "ordinal": ordinal,
                    "target_piece_id": match.target.id,
                    "source_piece_id": match.source.id,
                    "source_submission_version_id": match.member.submission_version_id,
                    "source_processing_run_id": match.member.processing_run_id,
                    "source_research_work_id": match.member.research_work_id,
                    "label": match.label,
                    "word_overlap": match.overlap,
                    "cosine": max(-1.0, min(1.0, match.cosine)),
                    "confirmation_score": match.confirmation,
                    "entailment_score": match.entailment,
                    "target_language": match.target.language,
                    "source_language": match.source.language,
                }
                for ordinal, match in enumerate(ordered, start=1)
            ],
        )
    finished = time.perf_counter()
    timings = {
        "load_ms": round((loaded - started) * 1000),
        "shortlist_ms": round((shortlisted - loaded) * 1000),
        "confirm_ms": round((confirmed_at - shortlisted) * 1000),
        "store_ms": round((finished - confirmed_at) * 1000),
        "total_ms": round((finished - started) * 1000),
        "target_pieces": len(target_rows),
        "corpus_pieces": len(source_rows),
        "candidates": len(candidates),
        "confirmed_pairs": len(to_confirm),
        "entailment_pairs": len(entailed),
    }
    connection.execute(
        update(similarity_reports)
        .where(similarity_reports.c.id == report_id)
        .values(
            index_version_id=index_id,
            compared_characters=sum(row.end - row.start for row in target_rows),
            stage_timings=timings,
        )
    )
    counts: dict[str, int] = {"verbatim": 0, "paraphrase": 0, "related_topic": 0}
    for match in ordered:
        counts[match.label] += 1
    return {
        "match_count": len(ordered),
        "label_counts": counts,
        "boilerplate_exclusions": len(shared),
        "source_projects": len({match.member.research_work_id for match in ordered}),
    }


# Reading


@dataclass(frozen=True, slots=True)
class PieceMatch:
    ordinal: int
    label: Label
    word_overlap: float
    cosine: float
    confirmation_score: float | None
    entailment_score: float | None
    source_submission_version_id: UUID
    source_research_work_id: UUID
    target_language: str
    source_language: str
    target_text: str
    source_text: str
    target_location: dict[str, int | None]
    source_location: dict[str, int | None]

    def labelled(self) -> LabelledPair:
        return LabelledPair(
            ordinal=self.ordinal,
            source_research_work_id=str(self.source_research_work_id),
            label=self.label,
            score=self._strength,
            target_start=int(self.target_location["start"] or 0),
            target_end=int(self.target_location["end"] or 0),
        )

    @property
    def _strength(self) -> float:
        if self.label == "verbatim":
            return self.word_overlap
        if self.label == "paraphrase":
            return self.confirmation_score or 0.0
        return self.cosine


def piece_matches_for_report(connection: Connection, report_id: UUID) -> list[PieceMatch]:
    target = similarity_pieces.alias("target_piece")
    source = similarity_pieces.alias("source_piece")
    rows = connection.execute(
        select(
            similarity_piece_matches,
            target.c.text.label("target_text"),
            target.c.start_offset.label("target_start"),
            target.c.end_offset.label("target_end"),
            target.c.page_number.label("target_page"),
            target.c.page_start.label("target_page_start"),
            target.c.page_end.label("target_page_end"),
            source.c.text.label("source_text"),
            source.c.page_number.label("source_page"),
            source.c.page_start.label("source_page_start"),
            source.c.page_end.label("source_page_end"),
        )
        .join(target, target.c.id == similarity_piece_matches.c.target_piece_id)
        .join(source, source.c.id == similarity_piece_matches.c.source_piece_id)
        .where(similarity_piece_matches.c.report_id == report_id)
        .order_by(similarity_piece_matches.c.ordinal)
    ).mappings()
    return [
        PieceMatch(
            ordinal=row["ordinal"],
            label=row["label"],
            word_overlap=row["word_overlap"],
            cosine=row["cosine"],
            confirmation_score=row["confirmation_score"],
            entailment_score=row["entailment_score"],
            source_submission_version_id=row["source_submission_version_id"],
            source_research_work_id=row["source_research_work_id"],
            target_language=row["target_language"],
            source_language=row["source_language"],
            target_text=row["target_text"],
            source_text=row["source_text"],
            target_location={
                "page_number": row["target_page"],
                "start_offset": row["target_page_start"],
                "end_offset": row["target_page_end"],
                "start": row["target_start"],
                "end": row["target_end"],
            },
            source_location={
                "page_number": row["source_page"],
                "start_offset": row["source_page_start"],
                "end_offset": row["source_page_end"],
            },
        )
        for row in rows
    ]


@dataclass(frozen=True, slots=True)
class Explanation:
    match_ordinal: int
    status: str
    explanation: str | None
    citations: list[str]
    provenance: dict[str, Any]
    unavailable_reason: str | None
    created_at: datetime


def explanations_for_report(connection: Connection, report_id: UUID) -> dict[int, Explanation]:
    return {
        row["match_ordinal"]: Explanation(
            match_ordinal=row["match_ordinal"],
            status=row["status"],
            explanation=row["explanation"],
            citations=list(row["citations"]),
            provenance=dict(row["provenance"]),
            unavailable_reason=row["unavailable_reason"],
            created_at=row["created_at"],
        )
        for row in connection.execute(
            select(similarity_explanations).where(similarity_explanations.c.report_id == report_id)
        ).mappings()
    }


# Explanations


def _call_provenance(call: CallProvenance, output_sha256: str | None) -> dict[str, Any]:
    return {
        "provider": call.provider,
        "provider_locality": call.provider_locality,
        "model": call.model,
        "model_revision": call.model_revision,
        "prompt_template_id": call.prompt_template_id,
        "prompt_template_version": call.prompt_template_version,
        "prompt_template_sha256": call.prompt_template_sha256,
        "policy_version": call.policy_version,
        "egress": call.egress,
        "input_references": [item.reference for item in call.inputs],
        "input_sha256": {item.reference: item.sent_sha256 for item in call.inputs},
        "output_sha256": output_sha256,
        "requested_at": call.requested_at.isoformat(),
        "completed_at": call.completed_at.isoformat(),
    }


_LANGUAGES = {"en": "English", "fr": "French"}
# A model may still write input references into its text; readers never need them.
_REF = r"(?:submission_version|similarity_report):[^\s,;)]+"
_REFERENCE_GROUP = re.compile(rf"\s*\(\s*{_REF}(?:\s*[,;]\s*{_REF})*\s*\)")
_REFERENCE = re.compile(rf"\s*\b{_REF}")


def readable_explanation(text: str) -> str:
    """The explanation without input references or the brackets they leave behind."""
    cleaned = _REFERENCE.sub("", _REFERENCE_GROUP.sub("", text))
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return re.sub(r"\s+([.,;:])", r"\1", cleaned).strip()


def _describe(match: PieceMatch) -> str:
    target = _LANGUAGES.get(match.target_language, "an undetermined language")
    source = _LANGUAGES.get(match.source_language, "an undetermined language")
    name = {"verbatim": "Verbatim", "paraphrase": "Paraphrase", "related_topic": "Related topic"}
    return (
        f"The similarity check labelled this pair {name[match.label]}. "
        f"The submitted passage is in {target}; the matched passage is in {source}."
    )


def explain(connection: Connection, job: ClaimedJob, gateway: AIGateway) -> None:
    report_id = UUID(str(job.payload["similarity_report_id"]))
    report = (
        connection.execute(
            select(similarity_reports).where(similarity_reports.c.id == report_id).with_for_update()
        )
        .mappings()
        .first()
    )
    if (
        report is None
        or report["status"] != "COMPLETE"
        or report["algorithm_version"] != (ALGORITHM_VERSION)
    ):
        return
    if explanations_for_report(connection, report_id):
        return
    matches = piece_matches_for_report(connection, report_id)
    by_ordinal = {match.ordinal: match for match in matches}
    groups = group_by_source(
        [match.labelled() for match in matches], report["compared_characters"] or 0
    )
    now = utc_now()
    for group in groups[:EXPLAINED_SOURCES]:
        match = by_ordinal[group.shown[0]]
        target_ref = f"submission_version:{report['submission_version_id']}/piece:{match.ordinal}"
        source_ref = (
            f"submission_version:{match.source_submission_version_id}/match:{match.ordinal}"
        )
        result = gateway.run(
            AIRequest(
                task="explain_similarity_match",
                purpose=EXPLANATION_PURPOSE,
                inputs=(
                    AIInput(
                        reference=target_ref, data_class="research_content", text=match.target_text
                    ),
                    AIInput(
                        reference=source_ref, data_class="research_content", text=match.source_text
                    ),
                    AIInput(
                        reference=f"similarity_report:{report_id}/match:{match.ordinal}",
                        data_class="internal_metadata",
                        text=_describe(match),
                    ),
                ),
            )
        )
        if not isinstance(result, AISucceeded) and result.reason == "disabled":
            return  # AI is off here: the report simply has no explanations.
        if isinstance(result, AISucceeded):
            output: Any = result.output
            provenance = _call_provenance(result.provenance, result.provenance.output_sha256)
            cited = {str(item) for item in output.source_references}
            # The report says an explanation cites both passages, so it must cite exactly
            # those two: one side alone, or the label input, would leave a claim unsupported.
            if cited == {target_ref, source_ref}:
                values: dict[str, Any] = {
                    "status": "COMPLETE",
                    "explanation": readable_explanation(str(output.explanation)),
                    "citations": sorted(cited),
                    "provenance": provenance,
                    "unavailable_reason": None,
                }
            else:
                values = {
                    "status": "UNAVAILABLE",
                    "explanation": None,
                    "citations": [],
                    "provenance": provenance,
                    "unavailable_reason": "invalid_output",
                }
        else:
            values = {
                "status": "UNAVAILABLE",
                "explanation": None,
                "citations": [],
                "provenance": (
                    {} if result.provenance is None else _call_provenance(result.provenance, None)
                ),
                "unavailable_reason": result.reason,
            }
        connection.execute(
            similarity_explanations.insert().values(
                report_id=report_id, match_ordinal=match.ordinal, created_at=now, **values
            )
        )
    record_audit(
        connection,
        action="similarity.explained",
        resource_type="similarity_report",
        resource_id=report_id,
        actor_user_id=None,
        actor_role="worker",
        occurred_at=now,
        details={"explained_sources": min(len(groups), EXPLAINED_SOURCES)},
    )


def queue_explanations(
    connection: Connection, report_id: UUID, *, correlation_id: UUID, now: datetime
) -> None:
    enqueue_job(
        connection,
        kind=EXPLAIN_JOB,
        payload={"similarity_report_id": str(report_id)},
        idempotency_key=f"similarity-explain:{report_id}",
        correlation_id=correlation_id,
        now=now,
        max_attempts=3,
    )


__all__ = [
    "ALGORITHM_VERSION",
    "EXPLAIN_JOB",
    "PIECES_JOB",
    "SEGMENTATION_VERSION",
    "THRESHOLDS",
    "CorpusNotReady",
    "Explanation",
    "PieceMatch",
    "configuration",
    "ensure_piece_jobs",
    "evaluate_v2",
    "explain",
    "explanations_for_report",
    "piece_matches_for_report",
    "prepare_pieces",
    "queue_explanations",
    "thresholds_of",
]
