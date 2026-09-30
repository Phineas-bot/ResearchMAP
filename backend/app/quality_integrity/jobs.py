"""Durable event and job handlers for deterministic compliance checks."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, select, update

from app.documents_submissions.events import (
    DOCUMENT_PROCESSING_COMPLETED,
    SUBMISSION_VERSION_SUBMITTED,
)
from app.documents_submissions.public import compliance_source
from app.identity.public import utc_now
from app.quality_integrity.compliance import (
    COMPLIANCE_JOB,
    SAFE_FAILURES,
    evaluate_rules,
    get_run,
    queue_automatic,
)
from app.quality_integrity.tables import (
    compliance_findings,
    compliance_runs,
    standard_activations,
    standard_versions,
)
from app.system.work import ClaimedJob, JobHandler, OutboxEvent, OutboxHandler


class ComplianceTemporarilyUnavailable(Exception):
    pass


def queue_ready_version(connection: Connection, event: OutboxEvent) -> None:
    version_id = UUID(str(event.payload["submission_version_id"]))
    queue_automatic(connection, version_id, correlation_id=event.correlation_id, now=utc_now())


def _fail(connection: Connection, run_id: UUID, code: str, *, now: datetime) -> None:
    safe_code = code if code in SAFE_FAILURES else "evaluation_unavailable"
    connection.execute(
        update(compliance_runs)
        .where(compliance_runs.c.id == run_id)
        .values(
            status="FAILED",
            failure_code=safe_code,
            failure_retryable=SAFE_FAILURES[safe_code][1],
            completed_at=now,
        )
    )


def evaluate_compliance(connection: Connection, job: ClaimedJob) -> None:
    run_id = UUID(str(job.payload["compliance_run_id"]))
    run = get_run(connection, run_id, lock=True)
    if run is None or run.status in {"COMPLETE", "FAILED", "NO_APPLICABLE_STANDARD"}:
        return
    now = utc_now()
    connection.execute(
        update(compliance_runs)
        .where(compliance_runs.c.id == run_id)
        .values(status="PROCESSING", started_at=run.started_at or now)
    )
    source = compliance_source(connection, run.submission_version_id)
    if source is None or source.processing_run_id != run.processing_run_id:
        _fail(connection, run_id, "source_unavailable", now=now)
        return
    if run.standard_version_id is None or run.activation_id is None:
        _fail(connection, run_id, "standard_unavailable", now=now)
        return
    standard = (
        connection.execute(
            select(
                standard_versions.c.rules,
                standard_versions.c.status,
                standard_activations.c.standard_version_id.label("activated_version_id"),
            )
            .join(
                standard_activations,
                standard_activations.c.id == run.activation_id,
            )
            .where(standard_versions.c.id == run.standard_version_id)
        )
        .mappings()
        .first()
    )
    if (
        standard is None
        or standard["status"] != "VALIDATED"
        or standard["activated_version_id"] != run.standard_version_id
    ):
        _fail(connection, run_id, "standard_unavailable", now=now)
        return
    try:
        findings = evaluate_rules(source, tuple(dict(rule) for rule in standard["rules"]))
        if findings:
            connection.execute(
                compliance_findings.insert(),
                [
                    {
                        "compliance_run_id": run_id,
                        "ordinal": item.ordinal,
                        "rule_id": item.rule_id,
                        "rule_type": item.rule_type,
                        "title": item.title,
                        "severity": item.severity,
                        "outcome": item.outcome,
                        "expected_value": item.expected_value,
                        "actual_value": item.actual_value,
                        "evidence": item.evidence,
                        "advisory_evidence": item.advisory_evidence,
                    }
                    for item in findings
                ],
            )
        connection.execute(
            update(compliance_runs)
            .where(compliance_runs.c.id == run_id)
            .values(
                status="COMPLETE",
                failure_code=None,
                failure_retryable=False,
                completed_at=now,
            )
        )
    except Exception as error:
        if job.attempts < job.max_attempts:
            raise ComplianceTemporarilyUnavailable from error
        _fail(connection, run_id, "evaluation_unavailable", now=now)


def compliance_outbox_handlers() -> dict[str, OutboxHandler]:
    return {
        DOCUMENT_PROCESSING_COMPLETED: queue_ready_version,
        SUBMISSION_VERSION_SUBMITTED: queue_ready_version,
    }


def compliance_job_handlers() -> dict[str, JobHandler]:
    return {COMPLIANCE_JOB: evaluate_compliance}


__all__ = ["compliance_job_handlers", "compliance_outbox_handlers"]
