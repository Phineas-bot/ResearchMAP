"""Publication governance policy and atomic projection creation (RM-070)."""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, exists, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.documents_submissions.public import (
    OutputRuleError,
    PublicationVersionSource,
    lock_publication_output,
    publication_version_source,
)
from app.governance_audit.public import record_audit
from app.identity.public import Principal
from app.organization.public import get_department, get_faculty
from app.publication.events import publication_decided, publication_requested
from app.publication.tables import (
    EMBARGO_SCOPES,
    METADATA_FIELDS,
    publication_decisions,
    publication_records,
    publication_requests,
)
from app.system.observability import current_correlation_id
from app.system.work import append_outbox_event

MetadataField = Literal[
    "TITLE",
    "PUBLIC_SUMMARY",
    "RESEARCH_TYPE",
    "OUTPUT_TYPE",
    "FACULTY",
    "DEPARTMENT",
]
EmbargoScope = Literal["NONE", "FULL_TEXT", "ALL_CONTENT"]
DecisionOutcome = Literal["APPROVED", "REJECTED"]


class PublicationRuleError(Exception):
    def __init__(
        self,
        kind: Literal["not_found", "forbidden", "conflict", "invalid"],
        code: str,
        message: str,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.code = code
        self.message = message
        self.details = dict(details or {})


@dataclass(frozen=True, slots=True)
class PublicationDecision:
    id: UUID
    request_id: UUID
    outcome: str
    rationale: str
    decided_by: UUID
    decided_as_role: str
    decided_at: datetime


@dataclass(frozen=True, slots=True)
class PublicationRecord:
    id: UUID
    public_identifier: str
    request_id: UUID
    decision_id: UUID
    title: str | None
    public_summary: str | None
    research_type: str | None
    output_type: str | None
    faculty_name: str | None
    department_name: str | None
    full_text_permitted: bool
    embargo_scope: str
    embargo_until: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class PublicationRequest:
    id: UUID
    research_output_id: UUID
    research_work_id: UUID
    department_id: UUID
    faculty_id: UUID
    requested_by: UUID
    metadata_fields: tuple[str, ...]
    output_title: str
    public_summary: str | None
    research_type: str
    output_type: str
    faculty_name: str
    department_name: str
    rights_basis: str
    full_text_permission: bool
    source_submission_version_id: UUID | None
    source_version_number: int | None
    source_original_filename: str | None
    source_media_type: str | None
    source_sha256: str | None
    source_storage_id: str | None
    embargo_scope: str
    embargo_until: datetime | None
    eligibility_reason: str
    work_status: str
    requested_at: datetime
    decision: PublicationDecision | None
    publication_record: PublicationRecord | None

    @property
    def state(self) -> str:
        return "PENDING" if self.decision is None else self.decision.outcome


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    return cleaned or None


def _digest(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def _correlation_id() -> UUID:
    value = current_correlation_id()
    return UUID(value) if value is not None else uuid4()


def _actor(principal: Principal) -> str:
    return principal.active_role.role_code if principal.active_role is not None else "authenticated"


def _not_found() -> PublicationRuleError:
    return PublicationRuleError("not_found", "not_found", "Resource not found.")


def _invalid(field: str, message: str) -> PublicationRuleError:
    return PublicationRuleError(
        "invalid",
        "publication_request_invalid",
        "The publication request contains invalid fields.",
        {"field_errors": [{"field": field, "message": message}]},
    )


def _is_reviewer(principal: Principal, faculty_id: UUID) -> bool:
    role = principal.active_role
    return (
        role is not None
        and role.role_code == "faculty_administrator"
        and role.scope.covers(faculty_id=faculty_id, department_id=None)
    )


def _decision(row: RowMapping | None) -> PublicationDecision | None:
    if row is None:
        return None
    return PublicationDecision(
        id=row["id"],
        request_id=row["publication_request_id"],
        outcome=row["outcome"],
        rationale=row["rationale"],
        decided_by=row["decided_by"],
        decided_as_role=row["decided_as_role"],
        decided_at=row["decided_at"],
    )


def _record(row: RowMapping | None) -> PublicationRecord | None:
    if row is None:
        return None
    return PublicationRecord(
        id=row["id"],
        public_identifier=row["public_identifier"],
        request_id=row["publication_request_id"],
        decision_id=row["publication_decision_id"],
        title=row["title"],
        public_summary=row["public_summary"],
        research_type=row["research_type"],
        output_type=row["output_type"],
        faculty_name=row["faculty_name"],
        department_name=row["department_name"],
        full_text_permitted=row["full_text_permitted"],
        embargo_scope=row["embargo_scope"],
        embargo_until=row["embargo_until"],
        created_at=row["created_at"],
    )


def _request(connection: Connection, row: RowMapping) -> PublicationRequest:
    decision_row = (
        connection.execute(
            select(publication_decisions).where(
                publication_decisions.c.publication_request_id == row["id"]
            )
        )
        .mappings()
        .first()
    )
    record_row = (
        connection.execute(
            select(publication_records).where(
                publication_records.c.publication_request_id == row["id"]
            )
        )
        .mappings()
        .first()
    )
    return PublicationRequest(
        id=row["id"],
        research_output_id=row["research_output_id"],
        research_work_id=row["research_work_id"],
        department_id=row["department_id"],
        faculty_id=row["faculty_id"],
        requested_by=row["requested_by"],
        metadata_fields=tuple(row["metadata_fields"]),
        output_title=row["output_title"],
        public_summary=row["public_summary"],
        research_type=row["research_type"],
        output_type=row["output_type"],
        faculty_name=row["faculty_name"],
        department_name=row["department_name"],
        rights_basis=row["rights_basis"],
        full_text_permission=row["full_text_permission"],
        source_submission_version_id=row["source_submission_version_id"],
        source_version_number=row["source_version_number"],
        source_original_filename=row["source_original_filename"],
        source_media_type=row["source_media_type"],
        source_sha256=row["source_sha256"],
        source_storage_id=row["source_storage_id"],
        embargo_scope=row["embargo_scope"],
        embargo_until=row["embargo_until"],
        eligibility_reason=row["eligibility_reason"],
        work_status=row["work_status"],
        requested_at=row["requested_at"],
        decision=_decision(decision_row),
        publication_record=_record(record_row),
    )


def _by_id(
    connection: Connection, request_id: UUID, *, lock: bool = False
) -> PublicationRequest | None:
    statement = select(publication_requests).where(publication_requests.c.id == request_id)
    if lock:
        statement = statement.with_for_update()
    row = connection.execute(statement).mappings().first()
    return None if row is None else _request(connection, row)


def _validate_fields(
    metadata_fields: Sequence[str],
    public_summary: str | None,
) -> tuple[tuple[str, ...], str | None]:
    selected = tuple(metadata_fields)
    if not selected:
        raise _invalid("body.metadata_fields", "Select at least one public metadata field.")
    if len(selected) != len(set(selected)) or any(item not in METADATA_FIELDS for item in selected):
        raise _invalid("body.metadata_fields", "Choose each supported metadata field once.")
    if "TITLE" not in selected:
        raise _invalid("body.metadata_fields", "Title is required for a public record.")
    summary = _clean(public_summary)
    if "PUBLIC_SUMMARY" in selected and summary is None:
        raise _invalid("body.public_summary", "Enter the approved public summary.")
    if "PUBLIC_SUMMARY" not in selected and summary is not None:
        raise _invalid(
            "body.public_summary",
            "Select Public summary before supplying a public summary.",
        )
    if summary is not None and len(summary) > 2000:
        raise _invalid("body.public_summary", "Keep the public summary to 2,000 characters.")
    return selected, summary


def _validate_source(
    connection: Connection,
    principal: Principal,
    *,
    research_work_id: UUID,
    full_text_permission: bool,
    source_submission_version_id: UUID | None,
    now: datetime,
) -> PublicationVersionSource | None:
    if not full_text_permission:
        if source_submission_version_id is not None:
            raise _invalid(
                "body.source_submission_version_id",
                "Choose a source version only when full-text publication is permitted.",
            )
        return None
    if source_submission_version_id is None:
        raise _invalid(
            "body.source_submission_version_id",
            "Choose the exact source version for full-text publication.",
        )
    source = publication_version_source(
        connection, principal, source_submission_version_id, now=now
    )
    if source is None or source.research_work_id != research_work_id:
        raise _not_found()
    if source.scan_status != "CLEAN":
        raise PublicationRuleError(
            "conflict",
            "publication_source_not_clean",
            "The selected source version is not available for publication.",
        )
    return source


def create_request(
    connection: Connection,
    principal: Principal,
    output_id: UUID,
    *,
    metadata_fields: Sequence[str],
    public_summary: str | None,
    rights_basis: str,
    full_text_permission: bool,
    source_submission_version_id: UUID | None,
    embargo_scope: str,
    embargo_until: datetime | None,
    idempotency_key: str,
    now: datetime,
) -> tuple[PublicationRequest, bool]:
    try:
        output, access = lock_publication_output(connection, principal, output_id, now=now)
    except OutputRuleError as error:
        raise _not_found() from error
    if not access.as_participant:
        raise PublicationRuleError(
            "forbidden",
            "publication_request_not_permitted",
            "Only an active researcher on this work may request publication.",
        )
    if access.status not in {"completed", "archived"}:
        raise PublicationRuleError(
            "conflict",
            "publication_not_eligible",
            "Publication can be requested only after the ResearchWork is completed.",
        )
    selected, summary = _validate_fields(metadata_fields, public_summary)
    rights = _clean(rights_basis)
    if rights is None or not 10 <= len(rights) <= 2000:
        raise _invalid(
            "body.rights_basis",
            "Explain the rights basis in 10 to 2,000 characters.",
        )
    if embargo_scope not in EMBARGO_SCOPES:
        raise _invalid("body.embargo.scope", "Choose a supported embargo scope.")
    if embargo_scope == "NONE" and embargo_until is not None:
        raise _invalid("body.embargo.until", "Remove the embargo date when no embargo applies.")
    if embargo_scope != "NONE" and (
        embargo_until is None or embargo_until.utcoffset() != timedelta(0) or embargo_until <= now
    ):
        raise _invalid("body.embargo.until", "Choose a future UTC embargo release time.")
    if embargo_scope == "FULL_TEXT" and not full_text_permission:
        raise _invalid(
            "body.embargo.scope",
            "A full-text embargo requires full-text publication permission.",
        )
    source = _validate_source(
        connection,
        principal,
        research_work_id=access.research_work_id,
        full_text_permission=full_text_permission,
        source_submission_version_id=source_submission_version_id,
        now=now,
    )
    department = get_department(connection, access.department_id)
    faculty = get_faculty(connection, access.faculty_id)
    assert department is not None and faculty is not None
    normalized = {
        "research_output_id": str(output.id),
        "metadata_fields": list(selected),
        "public_summary": summary,
        "rights_basis": rights,
        "full_text_permission": full_text_permission,
        "source_submission_version_id": (
            None if source is None else str(source.submission_version_id)
        ),
        "embargo_scope": embargo_scope,
        "embargo_until": None if embargo_until is None else embargo_until.isoformat(),
    }
    request_digest = _digest(normalized)
    existing_row = (
        connection.execute(
            select(publication_requests).where(
                publication_requests.c.requested_by == principal.user_id,
                publication_requests.c.idempotency_key == idempotency_key,
            )
        )
        .mappings()
        .first()
    )
    if existing_row is not None:
        if existing_row["request_digest"] != request_digest:
            raise PublicationRuleError(
                "conflict",
                "idempotency_key_reused",
                "This idempotency key was already used for another request.",
            )
        return _request(connection, existing_row), False
    if connection.execute(
        select(publication_records.c.id).where(
            publication_records.c.research_output_id == output.id
        )
    ).first():
        raise PublicationRuleError(
            "conflict",
            "output_already_published",
            "This output already has an approved publication projection.",
        )
    pending = connection.execute(
        select(publication_requests.c.id).where(
            publication_requests.c.research_output_id == output.id,
            ~exists(
                select(publication_decisions.c.id).where(
                    publication_decisions.c.publication_request_id == publication_requests.c.id
                )
            ),
        )
    ).first()
    if pending is not None:
        raise PublicationRuleError(
            "conflict",
            "publication_request_pending",
            "This output already has a publication request awaiting review.",
        )
    request_id = uuid4()
    values = {
        "id": request_id,
        "research_output_id": output.id,
        "research_work_id": access.research_work_id,
        "department_id": access.department_id,
        "faculty_id": access.faculty_id,
        "requested_by": principal.user_id,
        "idempotency_key": idempotency_key,
        "request_digest": request_digest,
        "metadata_fields": list(selected),
        "output_title": output.title,
        "public_summary": summary,
        "research_type": access.research_type,
        "output_type": output.output_type,
        "faculty_name": faculty.name,
        "department_name": department.name,
        "rights_basis": rights,
        "full_text_permission": full_text_permission,
        "source_submission_version_id": (None if source is None else source.submission_version_id),
        "source_version_number": None if source is None else source.version_number,
        "source_original_filename": None if source is None else source.original_filename,
        "source_media_type": None if source is None else source.media_type,
        "source_sha256": None if source is None else source.sha256,
        "source_storage_id": None if source is None else source.storage_id,
        "embargo_scope": embargo_scope,
        "embargo_until": embargo_until,
        "eligibility_reason": "ELIGIBLE_COMPLETED_OR_ARCHIVED",
        "work_status": access.status,
        "requested_at": now,
    }
    inserted = connection.execute(
        postgres_insert(publication_requests)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=[
                publication_requests.c.requested_by,
                publication_requests.c.idempotency_key,
            ]
        )
        .returning(publication_requests.c.id)
    ).scalar_one_or_none()
    if inserted is None:
        raced = (
            connection.execute(
                select(publication_requests).where(
                    publication_requests.c.requested_by == principal.user_id,
                    publication_requests.c.idempotency_key == idempotency_key,
                )
            )
            .mappings()
            .one()
        )
        if raced["request_digest"] != request_digest:
            raise PublicationRuleError(
                "conflict",
                "idempotency_key_reused",
                "This idempotency key was already used for another request.",
            )
        return _request(connection, raced), False
    record_audit(
        connection,
        action="publication.requested",
        resource_type="publication_request",
        resource_id=request_id,
        actor_user_id=principal.user_id,
        actor_role=_actor(principal),
        occurred_at=now,
        details={
            "research_output_id": str(output.id),
            "research_work_id": str(access.research_work_id),
            "metadata_fields": list(selected),
            "full_text_permission": full_text_permission,
            "embargo_scope": embargo_scope,
        },
    )
    append_outbox_event(
        connection,
        publication_requested(
            request_id,
            output_id=output.id,
            work_id=access.research_work_id,
            actor=_actor(principal),
            correlation_id=_correlation_id(),
        ),
        now=now,
    )
    row = (
        connection.execute(
            select(publication_requests).where(publication_requests.c.id == request_id)
        )
        .mappings()
        .one()
    )
    return _request(connection, row), True


def requests_for_output(
    connection: Connection,
    principal: Principal,
    output_id: UUID,
    *,
    now: datetime,
) -> list[PublicationRequest]:
    try:
        output, access = lock_publication_output(connection, principal, output_id, now=now)
    except OutputRuleError as error:
        raise _not_found() from error
    if not access.as_participant:
        raise PublicationRuleError(
            "forbidden",
            "publication_request_not_permitted",
            "Only an active researcher on this work may view its publication requests.",
        )
    rows = connection.execute(
        select(publication_requests)
        .where(
            publication_requests.c.research_output_id == output.id,
            publication_requests.c.requested_by == principal.user_id,
        )
        .order_by(publication_requests.c.requested_at.desc())
    ).mappings()
    return [_request(connection, row) for row in rows]


def review_queue(
    connection: Connection,
    principal: Principal,
    *,
    state: str,
) -> list[PublicationRequest]:
    role = principal.active_role
    if role is None or role.role_code != "faculty_administrator" or role.scope.faculty_id is None:
        raise PublicationRuleError(
            "forbidden",
            "publication_review_not_permitted",
            "Your active role does not allow publication review.",
        )
    statement = select(publication_requests).where(
        publication_requests.c.faculty_id == role.scope.faculty_id
    )
    decision_exists = exists(
        select(publication_decisions.c.id).where(
            publication_decisions.c.publication_request_id == publication_requests.c.id
        )
    )
    if state == "PENDING":
        statement = statement.where(~decision_exists)
    elif state == "DECIDED":
        statement = statement.where(decision_exists)
    rows = connection.execute(
        statement.order_by(publication_requests.c.requested_at, publication_requests.c.id)
    ).mappings()
    return [_request(connection, row) for row in rows]


def visible_request(
    connection: Connection,
    principal: Principal,
    request_id: UUID,
) -> PublicationRequest:
    request = _by_id(connection, request_id)
    if request is None or (
        request.requested_by != principal.user_id
        and not _is_reviewer(principal, request.faculty_id)
    ):
        raise _not_found()
    return request


def decide_request(
    connection: Connection,
    principal: Principal,
    request_id: UUID,
    *,
    outcome: str,
    rationale: str,
    idempotency_key: str,
    now: datetime,
) -> tuple[PublicationRequest, bool]:
    request = _by_id(connection, request_id, lock=True)
    if request is None:
        raise _not_found()
    if not _is_reviewer(principal, request.faculty_id):
        raise _not_found()
    if outcome not in {"APPROVED", "REJECTED"}:
        raise _invalid("body.outcome", "Choose approve or reject.")
    cleaned_rationale = _clean(rationale)
    if cleaned_rationale is None or not 10 <= len(cleaned_rationale) <= 2000:
        raise _invalid(
            "body.rationale",
            "Explain the decision in 10 to 2,000 characters.",
        )
    decision_digest = _digest(
        {
            "publication_request_id": str(request.id),
            "outcome": outcome,
            "rationale": cleaned_rationale,
        }
    )
    keyed = (
        connection.execute(
            select(publication_decisions).where(
                publication_decisions.c.decided_by == principal.user_id,
                publication_decisions.c.idempotency_key == idempotency_key,
            )
        )
        .mappings()
        .first()
    )
    if keyed is not None:
        if (
            keyed["publication_request_id"] != request.id
            or keyed["decision_digest"] != decision_digest
        ):
            raise PublicationRuleError(
                "conflict",
                "idempotency_key_reused",
                "This idempotency key was already used for another decision.",
            )
        recorded = _by_id(connection, request.id)
        assert recorded is not None
        return recorded, False
    if request.decision is not None:
        if request.decision.outcome == outcome and request.decision.rationale == cleaned_rationale:
            return request, False
        raise PublicationRuleError(
            "conflict",
            "publication_already_decided",
            "This publication request already has a terminal decision.",
        )
    decision_id = uuid4()
    connection.execute(
        publication_decisions.insert().values(
            id=decision_id,
            publication_request_id=request.id,
            outcome=outcome,
            rationale=cleaned_rationale,
            decided_by=principal.user_id,
            decided_as_role=_actor(principal),
            idempotency_key=idempotency_key,
            decision_digest=decision_digest,
            decided_at=now,
        )
    )
    record_id: UUID | None = None
    if outcome == "APPROVED":
        record_id = uuid4()
        selected = set(request.metadata_fields)
        connection.execute(
            publication_records.insert().values(
                id=record_id,
                public_identifier=f"RM-{record_id.hex.upper()}",
                publication_request_id=request.id,
                publication_decision_id=decision_id,
                research_output_id=request.research_output_id,
                research_work_id=request.research_work_id,
                source_submission_version_id=request.source_submission_version_id,
                source_storage_id=request.source_storage_id,
                source_sha256=request.source_sha256,
                metadata_fields=list(request.metadata_fields),
                title=request.output_title if "TITLE" in selected else None,
                public_summary=(request.public_summary if "PUBLIC_SUMMARY" in selected else None),
                research_type=(request.research_type if "RESEARCH_TYPE" in selected else None),
                output_type=request.output_type if "OUTPUT_TYPE" in selected else None,
                faculty_name=request.faculty_name if "FACULTY" in selected else None,
                department_name=(request.department_name if "DEPARTMENT" in selected else None),
                full_text_permitted=request.full_text_permission,
                embargo_scope=request.embargo_scope,
                embargo_until=request.embargo_until,
                created_at=now,
            )
        )
    action = "publication.approved" if outcome == "APPROVED" else "publication.rejected"
    record_audit(
        connection,
        action=action,
        resource_type="publication_request",
        resource_id=request.id,
        actor_user_id=principal.user_id,
        actor_role=_actor(principal),
        occurred_at=now,
        details={
            "publication_decision_id": str(decision_id),
            "publication_record_id": None if record_id is None else str(record_id),
            "outcome": outcome,
        },
    )
    append_outbox_event(
        connection,
        publication_decided(
            request.id,
            decision_id=decision_id,
            record_id=record_id,
            outcome=outcome,
            occurred_at=now,
            actor=_actor(principal),
            correlation_id=_correlation_id(),
        ),
        now=now,
    )
    recorded = _by_id(connection, request.id)
    assert recorded is not None
    return recorded, True
