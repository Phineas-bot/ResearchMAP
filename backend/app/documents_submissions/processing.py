"""Immutable processing runs and traceable extraction artifacts (RM-032)."""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, func, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.documents_submissions.events import document_processing_completed
from app.documents_submissions.tables import (
    document_processing_runs,
    document_processing_texts,
    extracted_references,
    extracted_sections,
    submission_version_scans,
    submission_versions,
)
from app.documents_submissions.versions import visible_version
from app.governance_audit.public import record_audit
from app.identity.public import Principal
from app.integrations.public import DocumentParser, ExtractedDocument
from app.research_knowledge.public import DocumentChunk, project_document_chunks
from app.system.observability import current_correlation_id
from app.system.work import append_outbox_event, background_jobs, enqueue_job

PROCESS_DOCUMENT_JOB = "documents_submissions.process_document"
CHUNKING_VERSION = "fixed-character-v1"
NORMALIZATION_VERSION = "researchmap-text-v1"
TERMINAL_STATUSES = frozenset({"COMPLETE", "PARTIAL", "FAILED"})
ProcessingStatus = Literal["QUEUED", "PROCESSING", "RETRYING", "COMPLETE", "PARTIAL", "FAILED"]
SAFE_FAILURES: dict[str, tuple[str, bool]] = {
    "parser_timeout": ("The document processor timed out.", True),
    "parser_unavailable": ("The document processor is temporarily unavailable.", True),
    "projection_unavailable": ("The extracted chunks could not be finalized.", True),
    "source_missing": ("The clean source file is unavailable.", True),
    "source_not_clean": ("Only a clean submission version can be processed.", False),
    "source_checksum_mismatch": ("The source failed its integrity check.", False),
    "unsupported_document": ("This document cannot be processed by the approved parser.", False),
    "unsafe_document": ("The document was refused by the processing safety limits.", False),
    "page_limit_exceeded": ("The document has too many pages to process safely.", False),
    "text_limit_exceeded": ("The extracted text is too large to process safely.", False),
    "invalid_parser_output": ("The document processor returned an invalid result.", False),
}
SAFE_WARNINGS = frozenset({"layout_incomplete", "page_text_missing"})


class ProcessingRuleError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass(frozen=True, slots=True)
class SectionSuggestion:
    ordinal: int
    title: str
    page_number: int | None
    start_offset: int
    end_offset: int


@dataclass(frozen=True, slots=True)
class ReferenceSuggestion:
    ordinal: int
    text: str
    page_number: int | None
    start_offset: int
    end_offset: int


@dataclass(frozen=True, slots=True)
class ProcessedArtifacts:
    normalized_text: str
    text_sha256: str
    page_count: int
    sections: tuple[SectionSuggestion, ...]
    references: tuple[ReferenceSuggestion, ...]
    chunks: tuple[DocumentChunk, ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ProcessingRun:
    id: UUID
    submission_version_id: UUID
    retry_of_run_id: UUID | None
    job_id: UUID | None
    requested_by: UUID | None
    status: str
    effective_status: ProcessingStatus
    source_sha256: str
    processor_name: str | None
    processor_version: str | None
    configuration: dict[str, Any]
    warnings: tuple[str, ...]
    failure_code: str | None
    failure_retryable: bool
    text_sha256: str | None
    page_count: int | None
    character_count: int | None
    section_count: int | None
    reference_count: int | None
    chunk_count: int | None
    active_for_retrieval: bool
    queued_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    job_attempts: int
    job_max_attempts: int
    job_available_at: datetime | None


def _configuration_sha(configuration: Mapping[str, object]) -> str:
    encoded = json.dumps(configuration, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _job_key(run_id: UUID) -> str:
    return f"document-processing:{run_id}"


def queue_initial_run(
    connection: Connection,
    version_id: UUID,
    *,
    correlation_id: UUID,
    now: datetime,
    max_attempts: int,
) -> UUID:
    """Create exactly one initial run for a cleared version, even for duplicate events."""
    version = (
        connection.execute(
            select(
                submission_versions.c.id,
                submission_versions.c.sha256,
                submission_version_scans.c.status,
            )
            .join(
                submission_version_scans,
                submission_version_scans.c.submission_version_id == submission_versions.c.id,
            )
            .where(submission_versions.c.id == version_id)
        )
        .mappings()
        .first()
    )
    if version is None or version["status"] != "CLEAN":
        raise ProcessingRuleError(409, "source_not_clean", SAFE_FAILURES["source_not_clean"][0])
    run_id = uuid4()
    configuration: dict[str, object] = {
        "normalization": NORMALIZATION_VERSION,
        "chunking": CHUNKING_VERSION,
    }
    inserted = connection.execute(
        postgres_insert(document_processing_runs)
        .values(
            id=run_id,
            submission_version_id=version_id,
            retry_of_run_id=None,
            job_id=None,
            requested_by=None,
            idempotency_key=None,
            status="QUEUED",
            source_sha256=version["sha256"],
            processor_name=None,
            processor_version=None,
            configuration=configuration,
            configuration_sha256=_configuration_sha(configuration),
            warnings=[],
            failure_code=None,
            failure_retryable=False,
            text_sha256=None,
            page_count=None,
            character_count=None,
            section_count=None,
            reference_count=None,
            chunk_count=None,
            active_for_retrieval=False,
            queued_at=now,
            started_at=None,
            completed_at=None,
        )
        .on_conflict_do_nothing()
        .returning(document_processing_runs.c.id)
    ).scalar_one_or_none()
    if inserted is None:
        return connection.execute(
            select(document_processing_runs.c.id).where(
                document_processing_runs.c.submission_version_id == version_id,
                document_processing_runs.c.retry_of_run_id.is_(None),
            )
        ).scalar_one()
    job_id = enqueue_job(
        connection,
        kind=PROCESS_DOCUMENT_JOB,
        payload={"processing_run_id": str(run_id)},
        idempotency_key=_job_key(run_id),
        correlation_id=correlation_id,
        now=now,
        max_attempts=max_attempts,
    )
    if job_id is None:
        raise RuntimeError("processing job idempotency conflict")
    connection.execute(
        update(document_processing_runs)
        .where(document_processing_runs.c.id == run_id)
        .values(job_id=job_id)
    )
    return run_id


def _normalized(value: str) -> str:
    lines = value.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join(line.rstrip() for line in lines).strip()


_HEADINGS = frozenset(
    {
        "abstract",
        "introduction",
        "background",
        "literature review",
        "methodology",
        "methods",
        "results",
        "discussion",
        "conclusion",
        "recommendations",
        "references",
        "bibliography",
    }
)
_REFERENCE = re.compile(r"^(?:\[?\d+\]?\.?|[A-Z][\w'-]+,).+")


def _lines_with_offsets(text: str) -> list[tuple[str, int, int]]:
    found: list[tuple[str, int, int]] = []
    offset = 0
    for raw in text.splitlines(keepends=True):
        line = raw.rstrip("\n")
        found.append((line, offset, offset + len(line)))
        offset += len(raw)
    if text and not found:
        found.append((text, 0, len(text)))
    return found


def _suggestions(
    text: str, *, page_number: int | None, section_start: int, reference_start: int
) -> tuple[list[SectionSuggestion], list[ReferenceSuggestion]]:
    sections: list[SectionSuggestion] = []
    references: list[ReferenceSuggestion] = []
    in_references = False
    for line, start, end in _lines_with_offsets(text):
        label = line.strip().rstrip(":").casefold()
        if label in _HEADINGS:
            sections.append(
                SectionSuggestion(
                    section_start + len(sections), line.strip(), page_number, start, end
                )
            )
            in_references = label in {"references", "bibliography"}
            continue
        if in_references and line.strip() and _REFERENCE.match(line.strip()):
            references.append(
                ReferenceSuggestion(
                    reference_start + len(references),
                    line.strip(),
                    page_number,
                    start,
                    end,
                )
            )
    return sections, references


def _chunks(
    text: str,
    *,
    source_kind: Literal["pdf_page", "docx_character"],
    page_number: int | None,
    maximum: int,
    first_ordinal: int,
) -> list[DocumentChunk]:
    chunks: list[DocumentChunk] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + maximum)
        if end < len(text):
            boundary = text.rfind("\n", start, end)
            if boundary > start:
                end = boundary
        if end <= start:
            end = min(len(text), start + maximum)
        value = text[start:end]
        if value:
            chunks.append(
                DocumentChunk(
                    ordinal=first_ordinal + len(chunks),
                    text=value,
                    text_sha256=hashlib.sha256(value.encode()).hexdigest(),
                    source_kind=source_kind,
                    page_number=page_number,
                    start_offset=start,
                    end_offset=end,
                )
            )
        start = end
        while start < len(text) and text[start] == "\n":
            start += 1
    return chunks


def prepare_artifacts(document: ExtractedDocument, *, chunk_characters: int) -> ProcessedArtifacts:
    if any(warning not in SAFE_WARNINGS for warning in document.warnings):
        raise ValueError("unsafe parser warning")
    sections: list[SectionSuggestion] = []
    references: list[ReferenceSuggestion] = []
    chunks: list[DocumentChunk] = []
    if document.kind == "pdf":
        if document.text is not None or not document.pages:
            raise ValueError("invalid pdf parser output")
        if [page.number for page in document.pages] != list(range(1, len(document.pages) + 1)):
            raise ValueError("invalid pdf page sequence")
        normalized_pages = [(_page.number, _normalized(_page.text)) for _page in document.pages]
        normalized_text = "\n\f\n".join(text for _, text in normalized_pages)
        for number, page_text in normalized_pages:
            found_sections, found_references = _suggestions(
                page_text,
                page_number=number,
                section_start=len(sections) + 1,
                reference_start=len(references) + 1,
            )
            sections.extend(found_sections)
            references.extend(found_references)
            chunks.extend(
                _chunks(
                    page_text,
                    source_kind="pdf_page",
                    page_number=number,
                    maximum=chunk_characters,
                    first_ordinal=len(chunks) + 1,
                )
            )
        page_count = len(normalized_pages)
    elif document.kind == "docx":
        if document.text is None or document.pages:
            raise ValueError("invalid docx parser output")
        normalized_text = _normalized(document.text)
        sections, references = _suggestions(
            normalized_text, page_number=None, section_start=1, reference_start=1
        )
        chunks = _chunks(
            normalized_text,
            source_kind="docx_character",
            page_number=None,
            maximum=chunk_characters,
            first_ordinal=1,
        )
        page_count = 0
    else:
        raise ValueError("unknown parser output")
    return ProcessedArtifacts(
        normalized_text=normalized_text,
        text_sha256=hashlib.sha256(normalized_text.encode()).hexdigest(),
        page_count=page_count,
        sections=tuple(sections),
        references=tuple(references),
        chunks=tuple(chunks),
        warnings=document.warnings,
    )


def persist_artifacts(
    connection: Connection,
    *,
    run_id: UUID,
    version_id: UUID,
    parser: DocumentParser,
    artifacts: ProcessedArtifacts,
    chunking_version: str,
    now: datetime,
) -> None:
    """Commit provenance, suggestions and chunk projection atomically."""
    terminal_status = "PARTIAL" if artifacts.warnings else "COMPLETE"
    active = terminal_status == "COMPLETE"
    connection.execute(
        document_processing_texts.insert().values(
            processing_run_id=run_id,
            normalized_text=artifacts.normalized_text,
        )
    )
    record_audit(
        connection,
        action="document_processing.completed",
        resource_type="document_processing_run",
        resource_id=run_id,
        actor_user_id=None,
        actor_role=None,
        occurred_at=now,
        details={
            "submission_version_id": str(version_id),
            "status": terminal_status,
            "page_count": artifacts.page_count,
            "character_count": len(artifacts.normalized_text),
            "section_count": len(artifacts.sections),
            "reference_count": len(artifacts.references),
            "chunk_count": len(artifacts.chunks),
            "text_sha256": artifacts.text_sha256,
        },
    )
    if artifacts.sections:
        connection.execute(
            extracted_sections.insert(),
            [
                {
                    "processing_run_id": run_id,
                    "ordinal": item.ordinal,
                    "title": item.title,
                    "page_number": item.page_number,
                    "start_offset": item.start_offset,
                    "end_offset": item.end_offset,
                    "validation_state": "UNVERIFIED",
                }
                for item in artifacts.sections
            ],
        )
    if artifacts.references:
        connection.execute(
            extracted_references.insert(),
            [
                {
                    "processing_run_id": run_id,
                    "ordinal": item.ordinal,
                    "reference_text": item.text,
                    "page_number": item.page_number,
                    "start_offset": item.start_offset,
                    "end_offset": item.end_offset,
                    "validation_state": "UNVERIFIED",
                }
                for item in artifacts.references
            ],
        )
    project_document_chunks(
        connection,
        processing_run_id=run_id,
        submission_version_id=version_id,
        chunks=artifacts.chunks,
        chunking_version=chunking_version,
        active_for_retrieval=active,
        now=now,
    )
    configuration = dict(parser.configuration) | {
        "normalization": NORMALIZATION_VERSION,
        "chunking": chunking_version,
    }
    connection.execute(
        update(document_processing_runs)
        .where(document_processing_runs.c.id == run_id)
        .values(
            status=terminal_status,
            processor_name=parser.name,
            processor_version=parser.version,
            configuration=configuration,
            configuration_sha256=_configuration_sha(configuration),
            warnings=list(artifacts.warnings),
            failure_code=None,
            failure_retryable=False,
            text_sha256=artifacts.text_sha256,
            page_count=artifacts.page_count,
            character_count=len(artifacts.normalized_text),
            section_count=len(artifacts.sections),
            reference_count=len(artifacts.references),
            chunk_count=len(artifacts.chunks),
            active_for_retrieval=active,
            completed_at=now,
        )
    )
    if active:
        # Committed with the run, so candidates follow every COMPLETE run exactly (RM-033).
        current = current_correlation_id()
        append_outbox_event(
            connection,
            document_processing_completed(
                run_id=run_id,
                version_id=version_id,
                correlation_id=UUID(current) if current is not None else run_id,
            ),
            now=now,
        )


def fail_run(
    connection: Connection,
    run_id: UUID,
    *,
    code: str,
    retryable: bool,
    parser: DocumentParser | None,
    now: datetime,
) -> None:
    if code not in SAFE_FAILURES:
        code = "invalid_parser_output"
        retryable = False
    values: dict[str, object] = {
        "status": "FAILED",
        "failure_code": code,
        "failure_retryable": retryable,
        "active_for_retrieval": False,
        "completed_at": now,
    }
    if parser is not None:
        configuration = dict(parser.configuration)
        values |= {
            "processor_name": parser.name,
            "processor_version": parser.version,
            "configuration": configuration,
            "configuration_sha256": _configuration_sha(configuration),
        }
    connection.execute(
        update(document_processing_runs)
        .where(document_processing_runs.c.id == run_id)
        .values(**values)
    )
    record_audit(
        connection,
        action="document_processing.failed",
        resource_type="document_processing_run",
        resource_id=run_id,
        actor_user_id=None,
        actor_role=None,
        occurred_at=now,
        details={"reason_code": code, "retryable": retryable},
    )


def processing_run_row(
    connection: Connection, run_id: UUID, *, lock: bool = False
) -> RowMapping | None:
    statement = select(document_processing_runs).where(document_processing_runs.c.id == run_id)
    if lock:
        statement = statement.with_for_update()
    return connection.execute(statement).mappings().first()


def _run(row: RowMapping) -> ProcessingRun:
    effective = cast(ProcessingStatus, row["status"])
    if row["status"] in {"QUEUED", "PROCESSING"}:
        if row["job_status"] == "running":
            effective = "PROCESSING"
        elif row["retry_of_run_id"] is not None or row["job_attempts"] > 0:
            effective = "RETRYING"
        else:
            effective = "QUEUED"
    return ProcessingRun(
        id=row["id"],
        submission_version_id=row["submission_version_id"],
        retry_of_run_id=row["retry_of_run_id"],
        job_id=row["job_id"],
        requested_by=row["requested_by"],
        status=row["status"],
        effective_status=effective,
        source_sha256=row["source_sha256"],
        processor_name=row["processor_name"],
        processor_version=row["processor_version"],
        configuration=dict(row["configuration"]),
        warnings=tuple(row["warnings"]),
        failure_code=row["failure_code"],
        failure_retryable=row["failure_retryable"],
        text_sha256=row["text_sha256"],
        page_count=row["page_count"],
        character_count=row["character_count"],
        section_count=row["section_count"],
        reference_count=row["reference_count"],
        chunk_count=row["chunk_count"],
        active_for_retrieval=row["active_for_retrieval"],
        queued_at=row["queued_at"],
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        job_attempts=row["job_attempts"] or 0,
        job_max_attempts=row["job_max_attempts"] or 0,
        job_available_at=row["job_available_at"],
    )


def runs_for_version(connection: Connection, version_id: UUID) -> list[ProcessingRun]:
    rows = connection.execute(
        select(
            document_processing_runs,
            background_jobs.c.status.label("job_status"),
            background_jobs.c.attempts.label("job_attempts"),
            background_jobs.c.max_attempts.label("job_max_attempts"),
            background_jobs.c.available_at.label("job_available_at"),
        )
        .outerjoin(background_jobs, background_jobs.c.id == document_processing_runs.c.job_id)
        .where(document_processing_runs.c.submission_version_id == version_id)
        .order_by(document_processing_runs.c.queued_at.desc(), document_processing_runs.c.id.desc())
    ).mappings()
    return [_run(row) for row in rows]


def retry_count(connection: Connection, version_id: UUID) -> int:
    return connection.execute(
        select(func.count())
        .select_from(document_processing_runs)
        .where(
            document_processing_runs.c.submission_version_id == version_id,
            document_processing_runs.c.retry_of_run_id.is_not(None),
        )
    ).scalar_one()


def queue_user_retry(
    connection: Connection,
    principal: Principal,
    source_run_id: UUID,
    *,
    idempotency_key: str,
    now: datetime,
    retry_limit: int,
    cooldown_seconds: int,
    max_attempts: int,
) -> tuple[UUID, bool]:
    """Queue a new run without mutating the terminal run it retries."""
    source = processing_run_row(connection, source_run_id, lock=True)
    if source is None:
        raise ProcessingRuleError(404, "not_found", "Resource not found.")
    _version, access = visible_version(
        connection, principal, source["submission_version_id"], now=now
    )
    if not access.as_participant:
        raise ProcessingRuleError(
            403,
            "retry_not_permitted",
            "Only active researchers taking part in this work can retry processing.",
        )
    keyed = (
        connection.execute(
            select(document_processing_runs).where(
                document_processing_runs.c.requested_by == principal.user_id,
                document_processing_runs.c.idempotency_key == idempotency_key,
            )
        )
        .mappings()
        .first()
    )
    if keyed is not None:
        if keyed["retry_of_run_id"] == source_run_id:
            return keyed["id"], False
        raise ProcessingRuleError(
            409,
            "idempotency_key_reused",
            "This idempotency key was already used for a different retry.",
        )
    eligible = source["status"] == "PARTIAL" or (
        source["status"] == "FAILED" and source["failure_retryable"]
    )
    if not eligible:
        raise ProcessingRuleError(
            409,
            "run_not_retryable",
            "This processing run is not eligible for a user retry.",
        )
    version_id = source["submission_version_id"]
    runs = list(
        connection.execute(
            select(document_processing_runs)
            .where(document_processing_runs.c.submission_version_id == version_id)
            .order_by(document_processing_runs.c.queued_at.desc())
            .with_for_update()
        ).mappings()
    )
    if any(row["status"] in {"QUEUED", "PROCESSING"} for row in runs):
        raise ProcessingRuleError(
            409,
            "processing_in_progress",
            "Document processing is already in progress for this version.",
        )
    retries = [row for row in runs if row["retry_of_run_id"] is not None]
    if len(retries) >= retry_limit:
        raise ProcessingRuleError(
            429,
            "retry_limit_reached",
            "The retry limit for this version has been reached.",
        )
    if retries and now < retries[0]["queued_at"] + timedelta(seconds=cooldown_seconds):
        remaining = max(
            1,
            int(
                (
                    retries[0]["queued_at"] + timedelta(seconds=cooldown_seconds) - now
                ).total_seconds()
            ),
        )
        raise ProcessingRuleError(
            429,
            "retry_cooldown",
            "Wait before retrying document processing again.",
            {"retry_after_seconds": remaining},
        )
    run_id = uuid4()
    configuration = {
        "normalization": NORMALIZATION_VERSION,
        "chunking": CHUNKING_VERSION,
    }
    connection.execute(
        document_processing_runs.insert().values(
            id=run_id,
            submission_version_id=version_id,
            retry_of_run_id=source_run_id,
            job_id=None,
            requested_by=principal.user_id,
            idempotency_key=idempotency_key,
            status="QUEUED",
            source_sha256=source["source_sha256"],
            processor_name=None,
            processor_version=None,
            configuration=configuration,
            configuration_sha256=_configuration_sha(configuration),
            warnings=[],
            failure_code=None,
            failure_retryable=False,
            text_sha256=None,
            page_count=None,
            character_count=None,
            section_count=None,
            reference_count=None,
            chunk_count=None,
            active_for_retrieval=False,
            queued_at=now,
            started_at=None,
            completed_at=None,
        )
    )
    job_id = enqueue_job(
        connection,
        kind=PROCESS_DOCUMENT_JOB,
        payload={"processing_run_id": str(run_id)},
        idempotency_key=_job_key(run_id),
        correlation_id=run_id,
        now=now,
        max_attempts=max_attempts,
    )
    assert job_id is not None
    connection.execute(
        update(document_processing_runs)
        .where(document_processing_runs.c.id == run_id)
        .values(job_id=job_id)
    )
    record_audit(
        connection,
        action="document_processing.retried",
        resource_type="document_processing_run",
        resource_id=run_id,
        actor_user_id=principal.user_id,
        actor_role=None if principal.active_role is None else principal.active_role.role_code,
        occurred_at=now,
        details={
            "submission_version_id": str(version_id),
            "retry_of_run_id": str(source_run_id),
        },
    )
    return run_id, True


def safe_failure(code: str | None) -> tuple[str, bool] | None:
    return None if code is None else SAFE_FAILURES.get(code, SAFE_FAILURES["invalid_parser_output"])


__all__ = [
    "CHUNKING_VERSION",
    "PROCESS_DOCUMENT_JOB",
    "ProcessingRuleError",
    "ProcessingRun",
    "ProcessingStatus",
    "TERMINAL_STATUSES",
    "fail_run",
    "persist_artifacts",
    "prepare_artifacts",
    "processing_run_row",
    "queue_user_retry",
    "queue_initial_run",
    "retry_count",
    "runs_for_version",
    "safe_failure",
]
