from datetime import datetime
from uuid import UUID

from app.system.work import OutboxMessage

RESEARCH_OUTPUT_CREATED = "documents_submissions.research_output_created"


def research_output_created(
    *,
    output_id: UUID,
    research_work_id: UUID,
    output_type: str,
    department_id: UUID,
    owner_user_id: UUID,
    actor_user_id: UUID,
    created_at: datetime,
    correlation_id: UUID,
) -> OutboxMessage:
    """A participant recorded an output of a ResearchWork. Titles stay out of events."""
    return OutboxMessage(
        event_type=RESEARCH_OUTPUT_CREATED,
        event_version=1,
        aggregate_type="research_output",
        aggregate_id=output_id,
        actor=f"user:{actor_user_id}",
        correlation_id=correlation_id,
        payload={
            "research_output_id": str(output_id),
            "research_work_id": str(research_work_id),
            "output_type": output_type,
            "department_id": str(department_id),
            "owner_user_id": str(owner_user_id),
            "created_at": created_at.isoformat(),
        },
    )


# RM-031 (issue #23). Filenames and file contents never enter events.
SUBMISSION_VERSION_UPLOADED = "documents_submissions.submission_version_uploaded"
SUBMISSION_VERSION_CLEARED = "documents_submissions.submission_version_cleared"
SUBMISSION_VERSION_QUARANTINED = "documents_submissions.submission_version_quarantined"
SUBMISSION_VERSION_SUBMITTED = "documents_submissions.submission_version_submitted"


def _version_message(
    event_type: str,
    *,
    version_id: UUID,
    submission_id: UUID,
    research_work_id: UUID,
    version_number: int,
    actor: str,
    correlation_id: UUID,
    extra: dict[str, str | int] | None = None,
) -> OutboxMessage:
    return OutboxMessage(
        event_type=event_type,
        event_version=1,
        aggregate_type="submission_version",
        aggregate_id=version_id,
        actor=actor,
        correlation_id=correlation_id,
        payload={
            "submission_version_id": str(version_id),
            "submission_id": str(submission_id),
            "research_work_id": str(research_work_id),
            "version_number": version_number,
        }
        | (extra or {}),
    )


def submission_version_uploaded(
    *,
    version_id: UUID,
    submission_id: UUID,
    research_work_id: UUID,
    version_number: int,
    actor_user_id: UUID,
    uploaded_at: datetime,
    correlation_id: UUID,
) -> OutboxMessage:
    """A version was accepted into quarantine; the worker scans it next."""
    return _version_message(
        SUBMISSION_VERSION_UPLOADED,
        version_id=version_id,
        submission_id=submission_id,
        research_work_id=research_work_id,
        version_number=version_number,
        actor=f"user:{actor_user_id}",
        correlation_id=correlation_id,
        extra={"uploaded_at": uploaded_at.isoformat()},
    )


def submission_version_scanned(
    *,
    clean: bool,
    version_id: UUID,
    submission_id: UUID,
    research_work_id: UUID,
    version_number: int,
    scanned_at: datetime,
    correlation_id: UUID,
) -> OutboxMessage:
    """The scan finished. Only a cleared version may be processed (RM-032)."""
    return _version_message(
        SUBMISSION_VERSION_CLEARED if clean else SUBMISSION_VERSION_QUARANTINED,
        version_id=version_id,
        submission_id=submission_id,
        research_work_id=research_work_id,
        version_number=version_number,
        actor="system:malware-scanner",
        correlation_id=correlation_id,
        extra={"scanned_at": scanned_at.isoformat()},
    )


def submission_version_submitted(
    *,
    version_id: UUID,
    submission_id: UUID,
    research_work_id: UUID,
    version_number: int,
    action: str,
    workflow_revision: int,
    actor_user_id: UUID,
    submitted_at: datetime,
    correlation_id: UUID,
) -> OutboxMessage:
    """A submission transition bound this exact version."""
    return _version_message(
        SUBMISSION_VERSION_SUBMITTED,
        version_id=version_id,
        submission_id=submission_id,
        research_work_id=research_work_id,
        version_number=version_number,
        actor=f"user:{actor_user_id}",
        correlation_id=correlation_id,
        extra={
            "action": action,
            "workflow_revision": workflow_revision,
            "submitted_at": submitted_at.isoformat(),
        },
    )


# RM-033 (issue #25). Identifiers only: no extracted text, values or rationale.
DOCUMENT_PROCESSING_COMPLETED = "documents_submissions.document_processing_completed"
SUBMISSION_METADATA_DECIDED = "documents_submissions.submission_metadata_decided"


def document_processing_completed(
    *, run_id: UUID, version_id: UUID, correlation_id: UUID
) -> OutboxMessage:
    """A processing run reached COMPLETE; metadata candidates are generated from it."""
    return OutboxMessage(
        event_type=DOCUMENT_PROCESSING_COMPLETED,
        event_version=1,
        aggregate_type="document_processing_run",
        aggregate_id=run_id,
        actor="system:document-processor",
        correlation_id=correlation_id,
        payload={
            "processing_run_id": str(run_id),
            "submission_version_id": str(version_id),
        },
    )


def submission_metadata_decided(
    *,
    candidate_id: UUID,
    decision_id: UUID,
    submission_id: UUID,
    research_work_id: UUID,
    field: str,
    decision: str,
    validated_revision: int | None,
    actor_user_id: UUID,
    decided_at: datetime,
    correlation_id: UUID,
) -> OutboxMessage:
    """A person decided a metadata candidate; accepting or correcting it adds a revision."""
    return OutboxMessage(
        event_type=SUBMISSION_METADATA_DECIDED,
        event_version=1,
        aggregate_type="metadata_candidate",
        aggregate_id=candidate_id,
        actor=f"user:{actor_user_id}",
        correlation_id=correlation_id,
        payload={
            "metadata_candidate_id": str(candidate_id),
            "metadata_decision_id": str(decision_id),
            "submission_id": str(submission_id),
            "research_work_id": str(research_work_id),
            "field": field,
            "decision": decision,
            "validated_revision": validated_revision,
            "decided_at": decided_at.isoformat(),
        },
    )
