"""Read-only evidence contracts exposed by quality and integrity."""

from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Connection

from app.quality_integrity.compliance import findings_for_run, runs_for_version

EvidenceStatus = Literal["PENDING", "AVAILABLE", "UNAVAILABLE"]


@dataclass(frozen=True, slots=True)
class ComplianceEvidence:
    status: EvidenceStatus
    reason: str | None
    run_id: UUID | None
    run_status: str | None
    standard_version_id: UUID | None
    findings: tuple[dict[str, Any], ...]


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


__all__ = ["ComplianceEvidence", "compliance_evidence"]
