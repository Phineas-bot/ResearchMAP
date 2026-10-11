"""Durable event and job handlers for internal similarity reports."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, update

from app.documents_submissions.events import (
    DOCUMENT_PROCESSING_COMPLETED,
    SUBMISSION_VERSION_SUBMITTED,
)
from app.documents_submissions.public import SimilaritySource, similarity_source
from app.governance_audit.public import record_audit
from app.identity.public import utc_now
from app.integrations.public import AIGateway
from app.intelligence.embeddings import (
    EmbedderProvider,
    Entailment,
    EntailmentProvider,
    ModelUnavailableError,
    Reranker,
    RerankerProvider,
)
from app.intelligence.model import ModelSpec
from app.quality_integrity import similarity_v2
from app.quality_integrity.similarity import (
    APPROVED_TEMPLATE_HASHES,
    SAFE_FAILURES,
    SIMILARITY_JOB,
    corpus_provenance,
    get_report,
    queue_automatic,
    report_input_digest,
    source_member,
)
from app.quality_integrity.similarity_evidence import materialize_similarity_evidence
from app.quality_integrity.tables import (
    similarity_matches,
    similarity_reports,
)
from app.research_knowledge.public import compare_document_chunks
from app.system.work import ClaimedJob, JobDeferred, JobHandler, OutboxEvent, OutboxHandler


class SimilarityTemporarilyUnavailable(Exception):
    pass


def _no_reranker() -> Reranker:
    raise ModelUnavailableError("The confirmation model is not configured.")


def _no_entailment() -> Entailment:
    raise ModelUnavailableError("The entailment model is not configured.")


# A worker without the models fails v2 reports as model_unavailable, never guesses.
_UNCONFIGURED = RerankerProvider(_no_reranker)
_NO_ENTAILMENT = EntailmentProvider(_no_entailment)


def queue_ready_version(connection: Connection, event: OutboxEvent) -> None:
    version_id = UUID(str(event.payload["submission_version_id"]))
    queue_automatic(connection, version_id, correlation_id=event.correlation_id, now=utc_now())


def _fail(connection: Connection, report_id: UUID, code: str, *, now: datetime) -> None:
    safe_code = code if code in SAFE_FAILURES else "analysis_unavailable"
    connection.execute(
        update(similarity_reports)
        .where(similarity_reports.c.id == report_id)
        .values(
            status="FAILED",
            failure_code=safe_code,
            failure_retryable=SAFE_FAILURES[safe_code][1],
            completed_at=now,
        )
    )
    record_audit(
        connection,
        action="similarity.failed",
        resource_type="similarity_report",
        resource_id=report_id,
        actor_user_id=None,
        actor_role="worker",
        occurred_at=now,
        details={"reason_code": safe_code},
    )


def evaluate_similarity(
    connection: Connection,
    job: ClaimedJob,
    embedders: EmbedderProvider,
    rerankers: RerankerProvider | None = None,
    entailments: EntailmentProvider | None = None,
) -> None:
    report_id = UUID(str(job.payload["similarity_report_id"]))
    report = get_report(connection, report_id, lock=True)
    if report is None or report.status in {"COMPLETE", "FAILED"}:
        return
    now = utc_now()
    connection.execute(
        update(similarity_reports)
        .where(similarity_reports.c.id == report_id)
        .values(status="PROCESSING", started_at=report.started_at or now)
    )
    target = similarity_source(connection, report.submission_version_id)
    corpus = corpus_provenance(connection, report.corpus_version_id)
    if (
        target is None
        or target.processing_run_id != report.processing_run_id
        or report_input_digest(
            target,
            str(corpus["digest"]),
            algorithm_version=report.algorithm_version,
            configuration=report.configuration,
        )
        != report.input_digest
    ):
        _fail(connection, report_id, "source_changed", now=now)
        return
    members = list(corpus["members"])
    corpus_runs: list[UUID] = []
    sources: list[SimilaritySource] = []
    for member in members:
        current = similarity_source(connection, UUID(str(member["submission_version_id"])))
        if current is None or source_member(current) != dict(member):
            _fail(connection, report_id, "corpus_changed", now=now)
            return
        corpus_runs.append(current.processing_run_id)
        sources.append(current)
    if report.algorithm_version == similarity_v2.ALGORITHM_VERSION:
        _evaluate_v2(
            connection,
            job,
            report_id,
            target=target,
            members=sources,
            configuration=report.configuration,
            queued_at=report.queued_at,
            corpus_version_id=report.corpus_version_id,
            rerankers=rerankers or _UNCONFIGURED,
            entailments=entailments or _NO_ENTAILMENT,
            spec=embedders.spec or embedders.get().spec,
            now=now,
        )
        return
    try:
        comparison = compare_document_chunks(
            connection,
            embedders.get(),
            target_run_id=target.processing_run_id,
            corpus_run_ids=corpus_runs,
            approved_template_hashes=APPROVED_TEMPLATE_HASHES,
            limit=int(report.configuration["maximum_matches"]),
            now=now,
        )
        match_evidence = materialize_similarity_evidence(comparison.matches)
        if match_evidence:
            connection.execute(
                similarity_matches.insert(),
                [
                    {
                        "report_id": report_id,
                        "ordinal": item.ordinal,
                        "target_chunk_id": item.target_chunk_id,
                        "source_chunk_id": item.source_chunk_id,
                        "source_submission_version_id": item.source_submission_version_id,
                        "source_processing_run_id": item.source_processing_run_id,
                        "score": item.score,
                        "target_text_sha256": item.target_text_sha256,
                        "source_text_sha256": item.source_text_sha256,
                        "target_coordinates": item.target_coordinates,
                        "source_coordinates": item.source_coordinates,
                        "target_excerpt": item.target_excerpt,
                        "source_excerpt": item.source_excerpt,
                    }
                    for item in match_evidence
                ],
            )
        connection.execute(
            update(similarity_reports)
            .where(similarity_reports.c.id == report_id)
            .values(
                status="COMPLETE",
                index_version_id=comparison.index_version_id,
                failure_code=None,
                failure_retryable=False,
                completed_at=now,
            )
        )
        record_audit(
            connection,
            action="similarity.completed",
            resource_type="similarity_report",
            resource_id=report_id,
            actor_user_id=None,
            actor_role="worker",
            occurred_at=now,
            details={
                "match_count": len(match_evidence),
                "approved_template_exclusions": comparison.approved_template_exclusions,
                "corpus_version_id": str(report.corpus_version_id),
            },
        )
    except ModelUnavailableError as error:
        if job.attempts < job.max_attempts:
            raise SimilarityTemporarilyUnavailable from error
        _fail(connection, report_id, "model_unavailable", now=now)
    except Exception as error:
        if job.attempts < job.max_attempts:
            raise SimilarityTemporarilyUnavailable from error
        _fail(connection, report_id, "analysis_unavailable", now=now)


def _evaluate_v2(
    connection: Connection,
    job: ClaimedJob,
    report_id: UUID,
    *,
    target: SimilaritySource,
    members: list[SimilaritySource],
    configuration: dict[str, Any],
    queued_at: datetime,
    corpus_version_id: UUID,
    rerankers: RerankerProvider,
    entailments: EntailmentProvider,
    spec: ModelSpec,
    now: datetime,
) -> None:
    try:
        counts = similarity_v2.evaluate_v2(
            connection,
            report_id,
            target=target,
            members=members,
            configuration=configuration,
            queued_at=queued_at,
            rerankers=rerankers,
            entailments=entailments,
            spec=spec,
            now=now,
        )
    except JobDeferred:
        raise
    except similarity_v2.CorpusNotReady:
        _fail(connection, report_id, "corpus_not_ready", now=now)
        return
    except ModelUnavailableError as error:
        if job.attempts < job.max_attempts:
            raise SimilarityTemporarilyUnavailable from error
        _fail(connection, report_id, "model_unavailable", now=now)
        return
    except Exception as error:
        if job.attempts < job.max_attempts:
            raise SimilarityTemporarilyUnavailable from error
        _fail(connection, report_id, "analysis_unavailable", now=now)
        return
    connection.execute(
        update(similarity_reports)
        .where(similarity_reports.c.id == report_id)
        .values(status="COMPLETE", failure_code=None, failure_retryable=False, completed_at=now)
    )
    record_audit(
        connection,
        action="similarity.completed",
        resource_type="similarity_report",
        resource_id=report_id,
        actor_user_id=None,
        actor_role="worker",
        occurred_at=now,
        details=counts | {"corpus_version_id": str(corpus_version_id)},
    )
    if counts["match_count"]:
        similarity_v2.queue_explanations(
            connection, report_id, correlation_id=job.correlation_id, now=now
        )


def similarity_outbox_handlers() -> dict[str, OutboxHandler]:
    return {
        DOCUMENT_PROCESSING_COMPLETED: queue_ready_version,
        SUBMISSION_VERSION_SUBMITTED: queue_ready_version,
    }


def similarity_job_handlers(
    embedders: EmbedderProvider,
    rerankers: RerankerProvider | None = None,
    gateway: AIGateway | None = None,
    entailments: EntailmentProvider | None = None,
) -> dict[str, JobHandler]:
    """Run by similarity workers (RM-106): reports, piece preparation, explanations."""
    explainer = gateway or AIGateway.disabled()
    return {
        SIMILARITY_JOB: lambda connection, job: evaluate_similarity(
            connection, job, embedders, rerankers, entailments
        ),
        similarity_v2.PIECES_JOB: lambda connection, job: similarity_v2.prepare_pieces(
            connection, job, embedders
        ),
        similarity_v2.EXPLAIN_JOB: lambda connection, job: similarity_v2.explain(
            connection, job, explainer
        ),
    }


__all__ = ["similarity_job_handlers", "similarity_outbox_handlers"]
