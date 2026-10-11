"""Immutable, explainable similarity reports over an exact authorized corpus."""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.documents_submissions.public import (
    SimilaritySource,
    similarity_corpus,
    similarity_source,
    submission_version_access,
)
from app.identity.public import Principal
from app.quality_integrity import similarity_v2
from app.quality_integrity.tables import (
    similarity_corpus_versions,
    similarity_matches,
    similarity_reports,
)
from app.research_knowledge.public import stored_chunks_for_runs
from app.system.work import enqueue_job

SIMILARITY_JOB = "quality_integrity.evaluate_similarity"
# New reports use paraphrase similarity v2 (RM-106, ADR-018). Reports queued before it
# keep the algorithm and configuration they recorded and are evaluated with them.
ALGORITHM_VERSION = similarity_v2.ALGORITHM_VERSION
CONFIGURATION: dict[str, Any] = similarity_v2.configuration()
LEGACY_ALGORITHM_VERSION = "submission-chunk-cosine-v1"
CORPUS_DEFINITION = "faculty-submitted-active-chunks-v1"
# V1 has no institution-supplied template catalogue yet. The algorithm accepts
# a versioned set and records exclusions; adding hashes is a configuration release.
APPROVED_TEMPLATE_HASHES: frozenset[str] = frozenset()
SAFE_FAILURES = {
    "source_changed": ("The exact source extraction is no longer available.", False),
    "corpus_changed": ("The frozen comparison corpus is no longer available.", True),
    "model_unavailable": ("The local comparison model is unavailable.", True),
    "corpus_not_ready": (
        "The documents to compare with are still being prepared. Rerun later.",
        True,
    ),
    "analysis_unavailable": ("The similarity analysis could not be completed.", True),
}


class SimilarityRuleError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class SimilarityReport:
    id: UUID
    submission_version_id: UUID
    processing_run_id: UUID
    corpus_version_id: UUID
    index_version_id: UUID | None
    rerun_of_report_id: UUID | None
    requested_by: UUID | None
    status: str
    algorithm_version: str
    configuration: dict[str, Any]
    configuration_digest: str
    input_digest: str
    failure_code: str | None
    failure_retryable: bool
    queued_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    # v2 reports (RM-106).
    compared_characters: int | None = None
    stage_timings: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class SimilarityMatch:
    ordinal: int
    target_chunk_id: UUID
    source_chunk_id: UUID
    source_submission_version_id: UUID
    source_processing_run_id: UUID
    score: float
    target_text_sha256: str
    source_text_sha256: str
    target_coordinates: dict[str, Any]
    source_coordinates: dict[str, Any]
    target_excerpt: str
    source_excerpt: str


def _json_digest(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def source_member(source: SimilaritySource) -> dict[str, str]:
    return {
        "submission_version_id": str(source.submission_version_id),
        "submission_id": str(source.submission_id),
        "research_work_id": str(source.research_work_id),
        "source_sha256": source.source_sha256,
        "processing_run_id": str(source.processing_run_id),
        "text_sha256": source.text_sha256,
    }


def report_input_digest(
    target: SimilaritySource,
    corpus_digest: str,
    *,
    algorithm_version: str = ALGORITHM_VERSION,
    configuration: dict[str, Any] | None = None,
) -> str:
    return _json_digest(
        {
            "target": source_member(target),
            "corpus_digest": corpus_digest,
            "algorithm_version": algorithm_version,
            "configuration_digest": _json_digest(
                CONFIGURATION if configuration is None else configuration
            ),
        }
    )


def _to_report(row: RowMapping) -> SimilarityReport:
    return SimilarityReport(
        id=row["id"],
        submission_version_id=row["submission_version_id"],
        processing_run_id=row["processing_run_id"],
        corpus_version_id=row["corpus_version_id"],
        index_version_id=row["index_version_id"],
        rerun_of_report_id=row["rerun_of_report_id"],
        requested_by=row["requested_by"],
        status=row["status"],
        algorithm_version=row["algorithm_version"],
        configuration=dict(row["configuration"]),
        configuration_digest=row["configuration_digest"],
        input_digest=row["input_digest"],
        failure_code=row["failure_code"],
        failure_retryable=row["failure_retryable"],
        queued_at=row["queued_at"],
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        compared_characters=row["compared_characters"],
        stage_timings=None if row["stage_timings"] is None else dict(row["stage_timings"]),
    )


def get_report(
    connection: Connection, report_id: UUID, *, lock: bool = False
) -> SimilarityReport | None:
    statement = select(similarity_reports).where(similarity_reports.c.id == report_id)
    if lock:
        statement = statement.with_for_update()
    row = connection.execute(statement).mappings().first()
    return None if row is None else _to_report(row)


def reports_for_version(connection: Connection, version_id: UUID) -> list[SimilarityReport]:
    rows = connection.execute(
        select(similarity_reports)
        .where(similarity_reports.c.submission_version_id == version_id)
        .order_by(similarity_reports.c.queued_at.desc(), similarity_reports.c.id.desc())
    ).mappings()
    return [_to_report(row) for row in rows]


def matches_for_report(connection: Connection, report_id: UUID) -> list[SimilarityMatch]:
    rows = connection.execute(
        select(similarity_matches)
        .where(similarity_matches.c.report_id == report_id)
        .order_by(similarity_matches.c.ordinal)
    ).mappings()
    return [
        SimilarityMatch(
            ordinal=row["ordinal"],
            target_chunk_id=row["target_chunk_id"],
            source_chunk_id=row["source_chunk_id"],
            source_submission_version_id=row["source_submission_version_id"],
            source_processing_run_id=row["source_processing_run_id"],
            score=row["score"],
            target_text_sha256=row["target_text_sha256"],
            source_text_sha256=row["source_text_sha256"],
            target_coordinates=dict(row["target_coordinates"]),
            source_coordinates=dict(row["source_coordinates"]),
            target_excerpt=row["target_excerpt"],
            source_excerpt=row["source_excerpt"],
        )
        for row in rows
    ]


def corpus_provenance(connection: Connection, corpus_id: UUID) -> dict[str, Any]:
    row = (
        connection.execute(
            select(similarity_corpus_versions).where(similarity_corpus_versions.c.id == corpus_id)
        )
        .mappings()
        .one()
    )
    return {
        "id": row["id"],
        "faculty_id": row["faculty_id"],
        "definition": row["definition"],
        "members": list(row["members"]),
        "exclusions": dict(row["exclusions"]),
        "digest": row["digest"],
        "created_at": row["created_at"],
    }


def _freeze_corpus(
    connection: Connection, target: SimilaritySource, *, now: datetime
) -> tuple[UUID, tuple[SimilaritySource, ...]]:
    corpus = similarity_corpus(connection, target)
    members = [source_member(item) for item in corpus.members]
    template_exclusions = (
        sum(
            chunk.text_sha256 in APPROVED_TEMPLATE_HASHES
            for chunk in stored_chunks_for_runs(
                connection,
                [target.processing_run_id, *(item.processing_run_id for item in corpus.members)],
            )
        )
        if APPROVED_TEMPLATE_HASHES
        else 0
    )
    exclusions = {
        "target_version": 1,
        "same_document_versions": corpus.same_document_exclusions,
        "approved_template_chunks": template_exclusions,
        "rules": ["target_version", "same_submission", "approved_template_hash"],
    }
    payload = {
        "faculty_id": str(target.faculty_id),
        "definition": CORPUS_DEFINITION,
        "members": members,
        "exclusions": exclusions,
    }
    digest = _json_digest(payload)
    corpus_id = uuid4()
    connection.execute(
        postgres_insert(similarity_corpus_versions)
        .values(
            id=corpus_id,
            faculty_id=target.faculty_id,
            definition=CORPUS_DEFINITION,
            members=members,
            exclusions=exclusions,
            digest=digest,
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["digest"])
    )
    frozen = connection.execute(
        select(similarity_corpus_versions.c.id).where(similarity_corpus_versions.c.digest == digest)
    ).scalar_one()
    return frozen, corpus.members


def queue_report(
    connection: Connection,
    version_id: UUID,
    *,
    requested_by: UUID | None,
    idempotency_key: str | None,
    correlation_id: UUID,
    now: datetime,
    rerun_of_report_id: UUID | None = None,
) -> tuple[SimilarityReport, bool]:
    target = similarity_source(connection, version_id)
    if target is None:
        raise SimilarityRuleError(
            409,
            "extraction_not_complete",
            "A submitted version with complete extraction is required.",
        )
    if requested_by is not None and idempotency_key is not None:
        replay = (
            connection.execute(
                select(similarity_reports).where(
                    similarity_reports.c.requested_by == requested_by,
                    similarity_reports.c.idempotency_key == idempotency_key,
                )
            )
            .mappings()
            .first()
        )
        if replay is not None:
            if replay["submission_version_id"] != version_id:
                raise SimilarityRuleError(
                    409,
                    "idempotency_key_reused",
                    "This idempotency key was already used for another request.",
                )
            return _to_report(replay), False
    if rerun_of_report_id is None:
        existing = (
            connection.execute(
                select(similarity_reports).where(
                    similarity_reports.c.submission_version_id == version_id,
                    similarity_reports.c.rerun_of_report_id.is_(None),
                )
            )
            .mappings()
            .first()
        )
        if existing is not None:
            return _to_report(existing), False
    corpus_id, members = _freeze_corpus(connection, target, now=now)
    corpus = corpus_provenance(connection, corpus_id)
    configuration_digest = _json_digest(CONFIGURATION)
    input_digest = report_input_digest(target, str(corpus["digest"]))
    report_id = uuid4()
    connection.execute(
        similarity_reports.insert().values(
            id=report_id,
            submission_version_id=version_id,
            processing_run_id=target.processing_run_id,
            corpus_version_id=corpus_id,
            index_version_id=None,
            rerun_of_report_id=rerun_of_report_id,
            job_id=None,
            requested_by=requested_by,
            idempotency_key=idempotency_key,
            status="QUEUED",
            algorithm_version=ALGORITHM_VERSION,
            configuration=CONFIGURATION,
            configuration_digest=configuration_digest,
            input_digest=input_digest,
            failure_code=None,
            failure_retryable=False,
            queued_at=now,
            started_at=None,
            completed_at=None,
        )
    )
    job_id = enqueue_job(
        connection,
        kind=SIMILARITY_JOB,
        payload={"similarity_report_id": str(report_id)},
        idempotency_key=f"similarity:{report_id}",
        correlation_id=correlation_id,
        now=now,
        max_attempts=3,
    )
    assert job_id is not None
    connection.execute(
        update(similarity_reports).where(similarity_reports.c.id == report_id).values(job_id=job_id)
    )
    # Every document compared needs its pieces embedded once; the report waits for them.
    similarity_v2.ensure_piece_jobs(
        connection, [target, *members], correlation_id=correlation_id, now=now
    )
    result = get_report(connection, report_id)
    assert result is not None
    return result, True


def queue_automatic(
    connection: Connection, version_id: UUID, *, correlation_id: UUID, now: datetime
) -> SimilarityReport | None:
    if similarity_source(connection, version_id) is None:
        return None
    report, _created = queue_report(
        connection,
        version_id,
        requested_by=None,
        idempotency_key=None,
        correlation_id=correlation_id,
        now=now,
    )
    return report


def queue_rerun(
    connection: Connection,
    principal: Principal,
    version_id: UUID,
    *,
    idempotency_key: str,
    correlation_id: UUID,
    now: datetime,
) -> tuple[SimilarityReport, bool]:
    access = submission_version_access(connection, principal, version_id, now=now)
    if access is None:
        raise SimilarityRuleError(404, "not_found", "The submission version was not found.")
    if not (
        access.as_participant
        or access.audience in {"supervisor", "examiner", "faculty_administrator"}
    ):
        raise SimilarityRuleError(403, "forbidden", "You cannot rerun this analysis.")
    replay = (
        connection.execute(
            select(similarity_reports).where(
                similarity_reports.c.requested_by == principal.user_id,
                similarity_reports.c.idempotency_key == idempotency_key,
            )
        )
        .mappings()
        .first()
    )
    if replay is not None:
        if replay["submission_version_id"] != version_id:
            raise SimilarityRuleError(
                409,
                "idempotency_key_reused",
                "This idempotency key was already used for another request.",
            )
        return _to_report(replay), False
    previous = reports_for_version(connection, version_id)
    if not previous:
        raise SimilarityRuleError(
            409, "initial_run_pending", "The initial run is not available yet."
        )
    if previous[0].status in {"QUEUED", "PROCESSING"}:
        raise SimilarityRuleError(
            409, "run_in_progress", "A similarity run is already in progress."
        )
    return queue_report(
        connection,
        version_id,
        requested_by=principal.user_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
        now=now,
        rerun_of_report_id=previous[0].id,
    )


__all__ = [
    "ALGORITHM_VERSION",
    "LEGACY_ALGORITHM_VERSION",
    "APPROVED_TEMPLATE_HASHES",
    "CONFIGURATION",
    "SAFE_FAILURES",
    "SIMILARITY_JOB",
    "SimilarityMatch",
    "SimilarityReport",
    "SimilarityRuleError",
    "corpus_provenance",
    "get_report",
    "matches_for_report",
    "queue_automatic",
    "queue_rerun",
    "report_input_digest",
    "reports_for_version",
    "source_member",
]
