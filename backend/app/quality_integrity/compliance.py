"""Deterministic compliance runs bound to exact source and standard versions."""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, select, update
from sqlalchemy.exc import IntegrityError

from app.documents_submissions.public import (
    ComplianceSource,
    compliance_source,
    submission_version_access,
)
from app.identity.public import Principal
from app.quality_integrity.document_text import (
    Location,
    abstract_region,
    heading_lines,
    keywords,
    locations,
    main_text_region,
)
from app.quality_integrity.standards import RANGE_TYPES
from app.quality_integrity.tables import (
    compliance_findings,
    compliance_runs,
    standard_activations,
    standard_profiles,
    standard_versions,
)
from app.system.work import enqueue_job

# v2 (RM-107): tolerant heading matching over the text, and range rules.
ENGINE_VERSION = "researchmap-compliance-v2"
COMPLIANCE_JOB = "quality_integrity.evaluate_compliance"
SAFE_FAILURES = {
    "source_unavailable": ("The exact extraction is no longer available.", True),
    "standard_unavailable": ("The selected standard is unavailable.", False),
    "evaluation_unavailable": ("The compliance check could not be completed.", True),
}
RuleOutcome = Literal["PASS", "FAIL", "NOT_EVALUATED"]


class ComplianceRuleError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class SelectedStandard:
    activation_id: UUID
    standard_version_id: UUID
    rules_schema_version: int
    rules: tuple[dict[str, Any], ...]
    effective_at: datetime


@dataclass(frozen=True, slots=True)
class Finding:
    ordinal: int
    rule_id: str
    rule_type: str
    title: str
    severity: str
    outcome: RuleOutcome
    expected_value: dict[str, object]
    actual_value: dict[str, object]
    evidence: dict[str, object]
    advisory_evidence: bool


@dataclass(frozen=True, slots=True)
class ComplianceRun:
    id: UUID
    submission_version_id: UUID
    processing_run_id: UUID
    standard_version_id: UUID | None
    activation_id: UUID | None
    retry_of_run_id: UUID | None
    requested_by: UUID | None
    run_kind: str
    binding_time: datetime
    status: str
    engine_version: str
    input_digest: str
    failure_code: str | None
    failure_retryable: bool
    queued_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


def select_standard(
    connection: Connection, source: ComplianceSource, *, at: datetime
) -> SelectedStandard | None:
    row = (
        connection.execute(
            select(
                standard_activations.c.id.label("activation_id"),
                standard_activations.c.effective_at,
                standard_versions.c.id.label("standard_version_id"),
                standard_versions.c.rules_schema_version,
                standard_versions.c.rules,
            )
            .join(
                standard_profiles,
                standard_profiles.c.id == standard_activations.c.profile_id,
            )
            .join(
                standard_versions,
                standard_versions.c.id == standard_activations.c.standard_version_id,
            )
            .where(
                standard_profiles.c.faculty_id == source.faculty_id,
                standard_profiles.c.research_type == source.research_type,
                standard_profiles.c.submission_requirement_code
                == source.submission_requirement_code,
                standard_activations.c.effective_at <= at,
                standard_versions.c.status == "VALIDATED",
            )
            .order_by(standard_activations.c.effective_at.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    return SelectedStandard(
        activation_id=row["activation_id"],
        standard_version_id=row["standard_version_id"],
        rules_schema_version=row["rules_schema_version"],
        rules=tuple(dict(rule) for rule in row["rules"]),
        effective_at=row["effective_at"],
    )


def _span(span: Any) -> dict[str, object]:
    return {
        "ordinal": span.ordinal,
        "page_number": span.page_number,
        "start_offset": span.start_offset,
        "end_offset": span.end_offset,
        "validation_state": span.validation_state,
    }


def _located(item: Location, ordinal: int) -> dict[str, object]:
    return {
        "ordinal": ordinal,
        "page_number": item.page_number,
        "start_offset": item.start_offset,
        "end_offset": item.end_offset,
        "validation_state": "UNVERIFIED",
    }


def _text_evidence(source: ComplianceSource, start: int, end: int) -> dict[str, object]:
    """One span per page the stretch touches, each relative to its own page."""
    found = locations(source.text, start, end, paginated=source.media_type == "application/pdf")
    return {
        "source": "RM-107",
        "validation_state": "UNVERIFIED",
        "spans": [_located(item, index) for index, item in enumerate(found, start=1)],
    }


def _measure(
    source: ComplianceSource, kind: str
) -> tuple[int | None, dict[str, object], dict[str, object]]:
    """A range rule's measured value, or None with the reason it couldn't be measured."""
    if kind == "PDF_PAGE_COUNT":
        evidence: dict[str, object] = {
            "source": "RM-032",
            "processing_run_id": str(source.processing_run_id),
        }
        if source.media_type != "application/pdf":
            return None, {"reason": "pagination_unavailable_for_document_type"}, evidence
        if source.page_count is None:
            return None, {"reason": "page_count_unavailable"}, evidence
        return source.page_count, {"count": source.page_count}, evidence
    unavailable: dict[str, object] = {
        "source": "RM-107",
        "validation_state": "UNVERIFIED",
        "spans": [],
    }
    if not source.text:
        return None, {"reason": "text_unavailable"}, unavailable
    if kind == "ABSTRACT_WORD_COUNT":
        region = abstract_region(source.text)
        if region is None:
            return None, {"reason": "abstract_not_found"}, unavailable
        return (
            region.words,
            {"count": region.words},
            _text_evidence(source, region.start, region.end),
        )
    if kind == "KEYWORD_COUNT":
        found = keywords(source.text)
        if found is None:
            return None, {"reason": "keywords_not_found"}, unavailable
        items, region = found
        return (
            len(items),
            {"count": len(items), "keywords": items},
            _text_evidence(source, region.start, region.end),
        )
    region = main_text_region(source.text)
    if region is None:
        return None, {"reason": "main_text_start_not_found"}, unavailable
    return region.words, {"count": region.words}, _text_evidence(source, region.start, region.end)


def _range_finding(source: ComplianceSource, rule: dict[str, Any], ordinal: int) -> Finding:
    """Below the minimum fails as an error; above the maximum fails as a warning (RM-107)."""
    kind = str(rule["type"])
    minimum = rule.get("minimum")
    maximum = rule.get("maximum")
    expected: dict[str, object] = {key: rule[key] for key in ("minimum", "maximum") if key in rule}
    value, actual, evidence = _measure(source, kind)
    severity = "ERROR" if minimum is not None else "WARNING"
    outcome: RuleOutcome
    if value is None:
        outcome = "NOT_EVALUATED"
    elif minimum is not None and value < minimum:
        outcome, severity = "FAIL", "ERROR"
    elif maximum is not None and value > maximum:
        outcome, severity = "FAIL", "WARNING"
    else:
        outcome = "PASS"
    return Finding(
        ordinal=ordinal,
        rule_id=str(rule["id"]),
        rule_type=kind,
        title=str(rule["title"]),
        severity=severity,
        outcome=outcome,
        expected_value=expected,
        actual_value=actual,
        evidence=evidence,
        advisory_evidence=kind != "PDF_PAGE_COUNT",
    )


def evaluate_rules(
    source: ComplianceSource, rules: tuple[dict[str, Any], ...]
) -> tuple[Finding, ...]:
    """Evaluate every allowlisted rule once, in stable configured order."""
    findings: list[Finding] = []
    for ordinal, rule in enumerate(rules, start=1):
        kind = rule["type"]
        if kind in RANGE_TYPES:
            findings.append(_range_finding(source, rule, ordinal))
            continue
        outcome: RuleOutcome
        expected: dict[str, object]
        actual: dict[str, object]
        evidence: dict[str, object]
        advisory = kind in {"REQUIRED_SECTION", "MIN_REFERENCE_COUNT"}
        if kind == "REQUIRED_SECTION" and source.text:
            # Tolerant (RM-107): any whole line that is the title or a listed alternative.
            expected_title = str(rule["section_title"])
            alternatives = [str(item) for item in rule.get("alternatives", [])]
            expected = {"section_title": expected_title}
            if alternatives:
                expected["alternatives"] = alternatives
            paginated = source.media_type == "application/pdf"
            found = heading_lines(source.text, [expected_title, *alternatives])
            outcome = "PASS" if found else "FAIL"
            actual = {"matched": bool(found)}
            evidence = {
                "source": "RM-107",
                "validation_state": "UNVERIFIED",
                # A heading is one line, so each match is one span.
                "spans": [
                    _located(item, index)
                    for index, item in enumerate(
                        (
                            span
                            for line in found
                            for span in locations(
                                source.text, line.start, line.end, paginated=paginated
                            )
                        ),
                        start=1,
                    )
                ],
            }
        elif kind == "REQUIRED_SECTION":
            # A run without stored text keeps the earlier exact match on extracted headings.
            expected_title = str(rule["section_title"])
            expected = {"section_title": expected_title}
            matches = [
                section
                for section in source.sections
                if section.text.casefold().strip() == expected_title.casefold().strip()
            ]
            if not source.sections:
                outcome = "NOT_EVALUATED"
                actual = {"reason": "unverified_section_evidence_unavailable"}
                evidence = {"source": "RM-032", "validation_state": "UNVERIFIED", "spans": []}
            else:
                outcome = "PASS" if matches else "FAIL"
                actual = {"matched": bool(matches)}
                evidence = {
                    "source": "RM-032",
                    "validation_state": "UNVERIFIED",
                    "spans": [_span(item) for item in matches],
                }
        elif kind == "MIN_REFERENCE_COUNT":
            minimum = int(rule["minimum"])
            expected = {"minimum": minimum}
            if not source.references:
                outcome = "NOT_EVALUATED"
                actual = {"reason": "unverified_reference_evidence_unavailable"}
                evidence = {"source": "RM-032", "validation_state": "UNVERIFIED", "spans": []}
            else:
                outcome = "PASS" if len(source.references) >= minimum else "FAIL"
                actual = {"count": len(source.references)}
                evidence = {
                    "source": "RM-032",
                    "validation_state": "UNVERIFIED",
                    "spans": [_span(item) for item in source.references],
                }
        elif kind == "MAX_PDF_PAGE_COUNT":
            maximum = int(rule["maximum"])
            expected = {"maximum": maximum}
            if source.media_type != "application/pdf":
                outcome = "NOT_EVALUATED"
                actual = {"reason": "pagination_unavailable_for_document_type"}
            elif source.page_count is None:
                outcome = "NOT_EVALUATED"
                actual = {"reason": "page_count_unavailable"}
            else:
                outcome = "PASS" if source.page_count <= maximum else "FAIL"
                actual = {"page_count": source.page_count}
            evidence = {"source": "RM-032", "processing_run_id": str(source.processing_run_id)}
            advisory = False
        else:
            raise ComplianceRuleError(
                500, "standard_unavailable", SAFE_FAILURES["standard_unavailable"][0]
            )
        findings.append(
            Finding(
                ordinal=ordinal,
                rule_id=str(rule["id"]),
                rule_type=str(kind),
                title=str(rule["title"]),
                severity=str(rule["severity"]),
                outcome=outcome,
                expected_value=expected,
                actual_value=actual,
                evidence=evidence,
                advisory_evidence=advisory,
            )
        )
    return tuple(findings)


def _digest(
    source: ComplianceSource,
    standard: SelectedStandard | None,
    *,
    kind: str,
) -> str:
    payload = {
        "submission_version_id": str(source.submission_version_id),
        "source_sha256": source.source_sha256,
        "processing_run_id": str(source.processing_run_id),
        "text_sha256": source.text_sha256,
        "standard_version_id": None if standard is None else str(standard.standard_version_id),
        "activation_id": None if standard is None else str(standard.activation_id),
        "rules_schema_version": None if standard is None else standard.rules_schema_version,
        "rules": None if standard is None else list(standard.rules),
        "engine_version": ENGINE_VERSION,
        "run_kind": kind,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _to_run(row: RowMapping) -> ComplianceRun:
    return ComplianceRun(
        id=row["id"],
        submission_version_id=row["submission_version_id"],
        processing_run_id=row["processing_run_id"],
        standard_version_id=row["standard_version_id"],
        activation_id=row["activation_id"],
        retry_of_run_id=row["retry_of_run_id"],
        requested_by=row["requested_by"],
        run_kind=row["run_kind"],
        binding_time=row["binding_time"],
        status=row["status"],
        engine_version=row["engine_version"],
        input_digest=row["input_digest"],
        failure_code=row["failure_code"],
        failure_retryable=row["failure_retryable"],
        queued_at=row["queued_at"],
        started_at=row["started_at"],
        completed_at=row["completed_at"],
    )


def get_run(connection: Connection, run_id: UUID, *, lock: bool = False) -> ComplianceRun | None:
    statement = select(compliance_runs).where(compliance_runs.c.id == run_id)
    if lock:
        statement = statement.with_for_update()
    row = connection.execute(statement).mappings().first()
    return None if row is None else _to_run(row)


def runs_for_version(connection: Connection, version_id: UUID) -> list[ComplianceRun]:
    rows = connection.execute(
        select(compliance_runs)
        .where(compliance_runs.c.submission_version_id == version_id)
        .order_by(compliance_runs.c.queued_at.desc(), compliance_runs.c.id.desc())
    ).mappings()
    return [_to_run(row) for row in rows]


def was_retried(connection: Connection, run_id: UUID) -> bool:
    return (
        connection.execute(
            select(compliance_runs.c.id).where(compliance_runs.c.retry_of_run_id == run_id)
        ).first()
        is not None
    )


def findings_for_run(connection: Connection, run_id: UUID) -> list[Finding]:
    rows = connection.execute(
        select(compliance_findings)
        .where(compliance_findings.c.compliance_run_id == run_id)
        .order_by(compliance_findings.c.ordinal)
    ).mappings()
    return [
        Finding(
            ordinal=row["ordinal"],
            rule_id=row["rule_id"],
            rule_type=row["rule_type"],
            title=row["title"],
            severity=row["severity"],
            outcome=row["outcome"],
            expected_value=row["expected_value"],
            actual_value=row["actual_value"],
            evidence=row["evidence"],
            advisory_evidence=row["advisory_evidence"],
        )
        for row in rows
    ]


def queue_run(
    connection: Connection,
    version_id: UUID,
    *,
    kind: Literal["SUBMITTED", "PRE_SUBMISSION"],
    binding_time: datetime,
    requested_by: UUID | None,
    idempotency_key: str | None,
    correlation_id: UUID,
    now: datetime,
    retry_of_run_id: UUID | None = None,
) -> ComplianceRun:
    source = compliance_source(connection, version_id)
    if source is None:
        raise ComplianceRuleError(
            409, "extraction_not_complete", "A complete extraction is required."
        )
    standard = select_standard(connection, source, at=binding_time)
    digest = _digest(source, standard, kind=kind)
    if requested_by is not None and idempotency_key is not None:
        replay = (
            connection.execute(
                select(compliance_runs).where(
                    compliance_runs.c.requested_by == requested_by,
                    compliance_runs.c.idempotency_key == idempotency_key,
                )
            )
            .mappings()
            .first()
        )
        if replay is not None:
            if (
                replay["submission_version_id"] != version_id
                or replay["run_kind"] != kind
                or replay["retry_of_run_id"] != retry_of_run_id
            ):
                raise ComplianceRuleError(
                    409,
                    "idempotency_key_reused",
                    "This idempotency key was already used for a different request.",
                )
            return _to_run(replay)
    # A first run is unique per digest; a failed run is retried at most once.
    duplicate = (
        connection.execute(
            select(compliance_runs).where(
                compliance_runs.c.input_digest == digest,
                compliance_runs.c.retry_of_run_id.is_(None),
            )
            if retry_of_run_id is None
            else select(compliance_runs).where(compliance_runs.c.retry_of_run_id == retry_of_run_id)
        )
        .mappings()
        .first()
    )
    if duplicate is not None:
        return _to_run(duplicate)
    run_id = uuid4()
    terminal = standard is None
    try:
        connection.execute(
            compliance_runs.insert().values(
                id=run_id,
                submission_version_id=version_id,
                processing_run_id=source.processing_run_id,
                standard_version_id=None if standard is None else standard.standard_version_id,
                activation_id=None if standard is None else standard.activation_id,
                retry_of_run_id=retry_of_run_id,
                job_id=None,
                requested_by=requested_by,
                idempotency_key=idempotency_key,
                run_kind=kind,
                binding_time=binding_time,
                status="NO_APPLICABLE_STANDARD" if terminal else "QUEUED",
                engine_version=ENGINE_VERSION,
                input_digest=digest,
                failure_code=None,
                failure_retryable=False,
                queued_at=now,
                started_at=None,
                completed_at=now if terminal else None,
            )
        )
    except IntegrityError as error:
        raise ComplianceRuleError(
            409,
            "compliance_request_conflict",
            "This compliance request conflicts with an existing run.",
        ) from error
    if not terminal:
        job_id = enqueue_job(
            connection,
            kind=COMPLIANCE_JOB,
            payload={"compliance_run_id": str(run_id)},
            idempotency_key=f"compliance:{run_id}",
            correlation_id=correlation_id,
            now=now,
            max_attempts=3,
        )
        assert job_id is not None
        connection.execute(
            update(compliance_runs).where(compliance_runs.c.id == run_id).values(job_id=job_id)
        )
    result = get_run(connection, run_id)
    assert result is not None
    return result


def queue_automatic(
    connection: Connection, version_id: UUID, *, correlation_id: UUID, now: datetime
) -> ComplianceRun | None:
    source = compliance_source(connection, version_id)
    if source is None or source.submitted_at is None:
        return None
    return queue_run(
        connection,
        version_id,
        kind="SUBMITTED",
        binding_time=source.submitted_at,
        requested_by=None,
        idempotency_key=None,
        correlation_id=correlation_id,
        now=now,
    )


def queue_retry(
    connection: Connection,
    principal: Principal,
    run_id: UUID,
    *,
    idempotency_key: str,
    correlation_id: UUID,
    now: datetime,
) -> ComplianceRun:
    previous = get_run(connection, run_id, lock=True)
    if previous is None:
        raise ComplianceRuleError(404, "not_found", "The compliance run was not found.")
    # Reports inherit the exact source version's visibility, so a hidden run is a 404.
    access = submission_version_access(
        connection, principal, previous.submission_version_id, now=now
    )
    if access is None:
        raise ComplianceRuleError(404, "not_found", "The compliance run was not found.")
    if not access.as_participant:
        raise ComplianceRuleError(
            403, "forbidden", "Only an active lead or co-researcher may retry this run."
        )
    if previous.status != "FAILED" or not previous.failure_retryable:
        raise ComplianceRuleError(
            409, "run_not_retryable", "This compliance run is not eligible for retry."
        )
    return queue_run(
        connection,
        previous.submission_version_id,
        kind=cast(Literal["SUBMITTED", "PRE_SUBMISSION"], previous.run_kind),
        binding_time=previous.binding_time,
        requested_by=principal.user_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
        now=now,
        retry_of_run_id=previous.id,
    )


__all__ = [
    "COMPLIANCE_JOB",
    "ENGINE_VERSION",
    "ComplianceRuleError",
    "ComplianceRun",
    "Finding",
    "SAFE_FAILURES",
    "evaluate_rules",
    "findings_for_run",
    "get_run",
    "queue_automatic",
    "queue_retry",
    "queue_run",
    "runs_for_version",
    "select_standard",
    "was_retried",
]
