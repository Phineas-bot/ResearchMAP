"""Read-only evidence contracts exposed by quality and integrity."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Connection

from app.documents_submissions.public import submission_version_access
from app.identity.public import Principal
from app.quality_integrity.compliance import findings_for_run, runs_for_version
from app.quality_integrity.similarity import (
    corpus_provenance,
    matches_for_report,
    reports_for_version,
)

EvidenceStatus = Literal["PENDING", "AVAILABLE", "UNAVAILABLE"]


@dataclass(frozen=True, slots=True)
class ComplianceEvidence:
    status: EvidenceStatus
    reason: str | None
    run_id: UUID | None
    run_status: str | None
    standard_version_id: UUID | None
    findings: tuple[dict[str, Any], ...]


@dataclass(frozen=True, slots=True)
class SimilarityEvidence:
    status: EvidenceStatus
    reason: str | None
    report_id: UUID | None
    run_status: str | None
    corpus_version_id: UUID | None
    corpus_definition: str | None
    corpus_digest: str | None
    algorithm_version: str | None
    configuration_digest: str | None
    exclusions: dict[str, Any]
    matches: tuple[dict[str, Any], ...]


def compliance_evidence(connection: Connection, version_id: UUID) -> ComplianceEvidence:
    """Latest deterministic report for an exact version, with explicit absence states."""
    runs = runs_for_version(connection, version_id)
    if not runs:
        return ComplianceEvidence("UNAVAILABLE", "NO_REPORT", None, None, None, ())
    run = runs[0]
    if run.status in {"QUEUED", "PROCESSING"}:
        return ComplianceEvidence("PENDING", None, run.id, run.status, run.standard_version_id, ())
    if run.status == "FAILED":
        return ComplianceEvidence(
            "UNAVAILABLE",
            run.failure_code or "EVALUATION_UNAVAILABLE",
            run.id,
            run.status,
            run.standard_version_id,
            (),
        )
    if run.status == "NO_APPLICABLE_STANDARD":
        return ComplianceEvidence(
            "UNAVAILABLE", "NO_APPLICABLE_STANDARD", run.id, run.status, None, ()
        )
    findings = findings_for_run(connection, run.id)
    return ComplianceEvidence(
        "AVAILABLE",
        None,
        run.id,
        run.status,
        run.standard_version_id,
        tuple(
            {
                "ordinal": item.ordinal,
                "rule_id": item.rule_id,
                "rule_type": item.rule_type,
                "title": item.title,
                "severity": item.severity,
                "outcome": item.outcome,
                "advisory_evidence": item.advisory_evidence,
            }
            for item in findings
        ),
    )


def similarity_evidence(
    connection: Connection,
    principal: Principal,
    version_id: UUID,
    *,
    now: datetime,
) -> SimilarityEvidence:
    """Latest report, filtering every match through exact source visibility."""
    reports = reports_for_version(connection, version_id)
    if not reports:
        return SimilarityEvidence(
            "UNAVAILABLE", "NO_REPORT", None, None, None, None, None, None, None, {}, ()
        )
    report = reports[0]
    corpus = corpus_provenance(connection, report.corpus_version_id)

    def evidence(
        status: EvidenceStatus,
        reason: str | None,
        matches: tuple[dict[str, Any], ...],
    ) -> SimilarityEvidence:
        return SimilarityEvidence(
            status=status,
            reason=reason,
            report_id=report.id,
            run_status=report.status,
            corpus_version_id=report.corpus_version_id,
            corpus_definition=str(corpus["definition"]),
            corpus_digest=str(corpus["digest"]),
            algorithm_version=report.algorithm_version,
            configuration_digest=report.configuration_digest,
            exclusions=dict(corpus["exclusions"]),
            matches=matches,
        )

    if report.status in {"QUEUED", "PROCESSING"}:
        return evidence("PENDING", None, ())
    if report.status == "FAILED":
        return evidence("UNAVAILABLE", report.failure_code or "analysis_unavailable", ())
    visible = [
        item
        for item in matches_for_report(connection, report.id)
        if submission_version_access(
            connection, principal, item.source_submission_version_id, now=now
        )
        is not None
    ]
    return evidence(
        "AVAILABLE",
        None,
        tuple(
            {
                "ordinal": item.ordinal,
                "score": item.score,
                "target_chunk_id": str(item.target_chunk_id),
                "source_chunk_id": str(item.source_chunk_id),
                "source_submission_version_id": str(item.source_submission_version_id),
                "target_coordinates": item.target_coordinates,
                "source_coordinates": item.source_coordinates,
                "target_excerpt": item.target_excerpt,
                "source_excerpt": item.source_excerpt,
                "target_file_url": f"/api/v1/submission-versions/{version_id}/file",
                "source_file_url": (
                    f"/api/v1/submission-versions/{item.source_submission_version_id}/file"
                ),
            }
            for item in visible
        ),
    )


__all__ = [
    "ComplianceEvidence",
    "SimilarityEvidence",
    "compliance_evidence",
    "similarity_evidence",
]
