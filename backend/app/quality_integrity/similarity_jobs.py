"""Durable event and job handlers for internal similarity reports."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, update

from app.documents_submissions.events import (
    DOCUMENT_PROCESSING_COMPLETED,
    SUBMISSION_VERSION_SUBMITTED,
)
from app.documents_submissions.public import similarity_source
from app.governance_audit.public import record_audit
from app.identity.public import utc_now
from app.intelligence.embeddings import EmbedderProvider, ModelUnavailableError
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
from app.quality_integrity.tables import (
    similarity_matches,
    similarity_reports,
)
from app.research_knowledge.public import compare_document_chunks
from app.system.work import ClaimedJob, JobHandler, OutboxEvent, OutboxHandler


class SimilarityTemporarilyUnavailable(Exception):
    pass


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
    connection: Connection, job: ClaimedJob, embedders: EmbedderProvider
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
        or report_input_digest(target, str(corpus["digest"])) != report.input_digest
    ):
        _fail(connection, report_id, "source_changed", now=now)
        return
    members = list(corpus["members"])
    corpus_runs: list[UUID] = []
    for member in members:
        current = similarity_source(connection, UUID(str(member["submission_version_id"])))
        if current is None or source_member(current) != dict(member):
            _fail(connection, report_id, "corpus_changed", now=now)
            return
        corpus_runs.append(current.processing_run_id)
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
        if comparison.matches:
            connection.execute(
                similarity_matches.insert(),
                [
                    {
                        "report_id": report_id,
                        "ordinal": ordinal,
                        "target_chunk_id": item.target.id,
                        "source_chunk_id": item.source.id,
                        "source_submission_version_id": item.source.submission_version_id,
                        "source_processing_run_id": item.source.processing_run_id,
                        "score": item.score,
                        "target_text_sha256": item.target.text_sha256,
                        "source_text_sha256": item.source.text_sha256,
                        "target_coordinates": {
                            "source_kind": item.target.source_kind,
                            "page_number": item.target.page_number,
                            "start_offset": item.target.start_offset,
                            "end_offset": item.target.end_offset,
                            "chunk_ordinal": item.target.ordinal,
                        },
                        "source_coordinates": {
                            "source_kind": item.source.source_kind,
                            "page_number": item.source.page_number,
                            "start_offset": item.source.start_offset,
                            "end_offset": item.source.end_offset,
                            "chunk_ordinal": item.source.ordinal,
                        },
                        "target_excerpt": item.target.text[:320],
                        "source_excerpt": item.source.text[:320],
                    }
                    for ordinal, item in enumerate(comparison.matches, start=1)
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
                "match_count": len(comparison.matches),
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


def similarity_outbox_handlers() -> dict[str, OutboxHandler]:
    return {
        DOCUMENT_PROCESSING_COMPLETED: queue_ready_version,
        SUBMISSION_VERSION_SUBMITTED: queue_ready_version,
    }


def similarity_job_handlers(embedders: EmbedderProvider) -> dict[str, JobHandler]:
    return {SIMILARITY_JOB: lambda connection, job: evaluate_similarity(connection, job, embedders)}


__all__ = ["similarity_job_handlers", "similarity_outbox_handlers"]
