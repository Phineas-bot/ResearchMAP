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
from app.publication.events import (
    PUBLICATION_WITHDRAWN,
    publication_decided,
    publication_record_changed,
    publication_requested,
)
from app.publication.tables import (
    EMBARGO_SCOPES,
    METADATA_FIELDS,
    publication_decisions,
    publication_embargo_releases,
    publication_record_authors,
    publication_record_research_areas,
    publication_records,
    publication_request_authors,
    publication_request_research_areas,
    publication_requests,
    publication_withdrawals,
)
from app.research_knowledge.public import verified_research_areas
from app.research_lifecycle.public import (
    SemesterFilter,
    publication_author_candidates,
    works_in_semester,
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
class PublicationWithdrawal:
    id: UUID
    rationale: str
    withdrawn_by: UUID
    withdrawn_as_role: str
    withdrawn_at: datetime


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
    # RM-071: approved display values, the audited embargo release and any withdrawal.
    authors: tuple[str, ...] = ()
    research_areas: tuple[str, ...] = ()
    embargo_released_at: datetime | None = None
    withdrawal: PublicationWithdrawal | None = None


@dataclass(frozen=True, slots=True)
class SelectedAuthor:
    user_id: UUID
    display_name: str


@dataclass(frozen=True, slots=True)
class SelectedArea:
    id: UUID
    name: str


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
    authors: tuple[SelectedAuthor, ...] = ()
    research_areas: tuple[SelectedArea, ...] = ()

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


def _record(connection: Connection, row: RowMapping | None) -> PublicationRecord | None:
    if row is None:
        return None
    authors = connection.execute(
        select(publication_record_authors.c.display_name)
        .where(publication_record_authors.c.publication_record_id == row["id"])
        .order_by(publication_record_authors.c.position)
    ).scalars()
    areas = connection.execute(
        select(publication_record_research_areas.c.name)
        .where(publication_record_research_areas.c.publication_record_id == row["id"])
        .order_by(publication_record_research_areas.c.position)
    ).scalars()
    released_at = connection.execute(
        select(publication_embargo_releases.c.released_at).where(
            publication_embargo_releases.c.publication_record_id == row["id"]
        )
    ).scalar_one_or_none()
    withdrawn = (
        connection.execute(
            select(publication_withdrawals).where(
                publication_withdrawals.c.publication_record_id == row["id"]
            )
        )
        .mappings()
        .first()
    )
    return PublicationRecord(
        authors=tuple(authors),
        research_areas=tuple(areas),
        embargo_released_at=released_at,
        withdrawal=(
            None
            if withdrawn is None
            else PublicationWithdrawal(
                id=withdrawn["id"],
                rationale=withdrawn["rationale"],
                withdrawn_by=withdrawn["withdrawn_by"],
                withdrawn_as_role=withdrawn["withdrawn_as_role"],
                withdrawn_at=withdrawn["withdrawn_at"],
            )
        ),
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
        publication_record=_record(connection, record_row),
        authors=tuple(
            SelectedAuthor(author.user_id, author.display_name)
            for author in connection.execute(
                select(publication_request_authors)
                .where(publication_request_authors.c.publication_request_id == row["id"])
                .order_by(publication_request_authors.c.position)
            )
        ),
        research_areas=tuple(
            SelectedArea(area.research_area_id, area.name)
            for area in connection.execute(
                select(publication_request_research_areas)
                .where(publication_request_research_areas.c.publication_request_id == row["id"])
                .order_by(publication_request_research_areas.c.position)
            )
        ),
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


MAX_AUTHORS = 50
MAX_AREAS = 20


def _validate_selection(
    connection: Connection,
    research_work_id: UUID,
    author_user_ids: Sequence[UUID],
    research_area_ids: Sequence[UUID],
) -> tuple[tuple[SelectedAuthor, ...], tuple[SelectedArea, ...]]:
    """Authors must be active participants; areas must be verified for this work."""
    if len(author_user_ids) > MAX_AUTHORS or len(set(author_user_ids)) != len(author_user_ids):
        raise _invalid("body.author_user_ids", "Choose each author once, at most 50.")
    candidates = {
        candidate.user_id: candidate
        for candidate in publication_author_candidates(connection, research_work_id)
    }
    if any(user_id not in candidates for user_id in author_user_ids):
        raise _invalid(
            "body.author_user_ids",
            "Authors must be the lead researcher or an active co-researcher of this work.",
        )
    if len(research_area_ids) > MAX_AREAS or len(set(research_area_ids)) != len(research_area_ids):
        raise _invalid("body.research_area_ids", "Choose each research area once, at most 20.")
    verified = {area.id: area for area in verified_research_areas(connection, research_work_id)}
    if any(area_id not in verified for area_id in research_area_ids):
        raise _invalid(
            "body.research_area_ids",
            "Choose only research areas that have been verified for this work.",
        )
    return (
        tuple(
            SelectedAuthor(user_id, candidates[user_id].display_name) for user_id in author_user_ids
        ),
        tuple(SelectedArea(area_id, verified[area_id].name) for area_id in research_area_ids),
    )


@dataclass(frozen=True, slots=True)
class AuthorOption:
    user_id: UUID
    display_name: str
    contribution_role: str


@dataclass(frozen=True, slots=True)
class PublicationOptions:
    authors: tuple[AuthorOption, ...]
    research_areas: tuple[SelectedArea, ...]


def publication_options(
    connection: Connection, principal: Principal, output_id: UUID, *, now: datetime
) -> PublicationOptions:
    """The authors and research areas a requester may select for this output."""
    try:
        _, access = lock_publication_output(connection, principal, output_id, now=now)
    except OutputRuleError as error:
        raise _not_found() from error
    if not access.as_participant:
        raise PublicationRuleError(
            "forbidden",
            "publication_request_not_permitted",
            "Only an active researcher on this work may request publication.",
        )
    return PublicationOptions(
        authors=tuple(
            AuthorOption(item.user_id, item.display_name, item.contribution_role)
            for item in publication_author_candidates(connection, access.research_work_id)
        ),
        research_areas=tuple(
            SelectedArea(area.id, area.name)
            for area in verified_research_areas(connection, access.research_work_id)
        ),
    )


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
    author_user_ids: Sequence[UUID] = (),
    research_area_ids: Sequence[UUID] = (),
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
    authors, areas = _validate_selection(
        connection, access.research_work_id, author_user_ids, research_area_ids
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
    # Added only when chosen, so RM-070 request digests and their retries are unchanged.
    if authors:
        normalized["author_user_ids"] = [str(author.user_id) for author in authors]
    if areas:
        normalized["research_area_ids"] = [str(area.id) for area in areas]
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
    if authors:
        connection.execute(
            publication_request_authors.insert(),
            [
                {
                    "publication_request_id": request_id,
                    "position": position,
                    "user_id": author.user_id,
                    "display_name": author.display_name,
                }
                for position, author in enumerate(authors, start=1)
            ],
        )
    if areas:
        connection.execute(
            publication_request_research_areas.insert(),
            [
                {
                    "publication_request_id": request_id,
                    "position": position,
                    "research_area_id": area.id,
                    "name": area.name,
                }
                for position, area in enumerate(areas, start=1)
            ],
        )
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
            "author_count": len(authors),
            "research_area_ids": [str(area.id) for area in areas],
        },
    )
    append_outbox_event(
        connection,
        publication_requested(
            request_id,
            output_id=output.id,
            work_id=access.research_work_id,
            requested_by=principal.user_id,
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
    research_type: str | None = None,
    semester: SemesterFilter = None,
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
    # RM-105: the dean's queue by research type and the work's semester.
    if research_type is not None:
        statement = statement.where(publication_requests.c.research_type == research_type)
    if semester is not None:
        statement = statement.where(
            publication_requests.c.research_work_id.in_(works_in_semester(semester))
        )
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
        # Display values only: the public projection holds no user or area identifiers.
        if request.authors:
            connection.execute(
                publication_record_authors.insert(),
                [
                    {
                        "publication_record_id": record_id,
                        "position": position,
                        "display_name": author.display_name,
                    }
                    for position, author in enumerate(request.authors, start=1)
                ],
            )
        if request.research_areas:
            connection.execute(
                publication_record_research_areas.insert(),
                [
                    {"publication_record_id": record_id, "position": position, "name": area.name}
                    for position, area in enumerate(request.research_areas, start=1)
                ],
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
            work_id=request.research_work_id,
            requested_by=request.requested_by,
            occurred_at=now,
            actor=_actor(principal),
            correlation_id=_correlation_id(),
        ),
        now=now,
    )
    recorded = _by_id(connection, request.id)
    assert recorded is not None
    return recorded, True


def _record_scope(
    connection: Connection, record_id: UUID, *, lock: bool = False
) -> tuple[RowMapping, UUID] | None:
    statement = select(publication_records).where(publication_records.c.id == record_id)
    if lock:
        # Serializes withdrawal with embargo release. Row locks fire no update trigger.
        statement = statement.with_for_update()
    row = connection.execute(statement).mappings().first()
    if row is None:
        return None
    faculty_id = connection.execute(
        select(publication_requests.c.faculty_id).where(
            publication_requests.c.id == row["publication_request_id"]
        )
    ).scalar_one()
    return row, faculty_id


def withdraw_record(
    connection: Connection,
    principal: Principal,
    record_id: UUID,
    *,
    rationale: str,
    idempotency_key: str,
    now: datetime,
) -> tuple[PublicationRecord, bool]:
    """Remove a record from public access at once. The record and its history are kept."""
    scoped = _record_scope(connection, record_id, lock=True)
    if scoped is None or not _is_reviewer(principal, scoped[1]):
        raise _not_found()
    row = scoped[0]
    cleaned = _clean(rationale)
    if cleaned is None or not 10 <= len(cleaned) <= 2000:
        raise PublicationRuleError(
            "invalid",
            "publication_withdrawal_invalid",
            "The withdrawal contains invalid fields.",
            {
                "field_errors": [
                    {
                        "field": "body.rationale",
                        "message": "Explain the withdrawal in 10 to 2,000 characters.",
                    }
                ]
            },
        )
    digest = _digest({"publication_record_id": str(record_id), "rationale": cleaned})
    keyed = (
        connection.execute(
            select(publication_withdrawals).where(
                publication_withdrawals.c.withdrawn_by == principal.user_id,
                publication_withdrawals.c.idempotency_key == idempotency_key,
            )
        )
        .mappings()
        .first()
    )
    if keyed is not None and (
        keyed["publication_record_id"] != record_id or keyed["withdrawal_digest"] != digest
    ):
        raise PublicationRuleError(
            "conflict",
            "idempotency_key_reused",
            "This idempotency key was already used for another withdrawal.",
        )
    existing = _record(connection, row)
    assert existing is not None
    if existing.withdrawal is not None:
        if keyed is not None or existing.withdrawal.rationale == cleaned:
            return existing, False
        raise PublicationRuleError(
            "conflict",
            "publication_already_withdrawn",
            "This publication has already been withdrawn.",
        )
    withdrawal_id = uuid4()
    connection.execute(
        publication_withdrawals.insert().values(
            id=withdrawal_id,
            publication_record_id=record_id,
            rationale=cleaned,
            withdrawn_by=principal.user_id,
            withdrawn_as_role=_actor(principal),
            idempotency_key=idempotency_key,
            withdrawal_digest=digest,
            withdrawn_at=now,
        )
    )
    record_audit(
        connection,
        action="publication.withdrawn",
        resource_type="publication_record",
        resource_id=record_id,
        actor_user_id=principal.user_id,
        actor_role=_actor(principal),
        occurred_at=now,
        details={
            "publication_withdrawal_id": str(withdrawal_id),
            "publication_request_id": str(row["publication_request_id"]),
        },
    )
    append_outbox_event(
        connection,
        publication_record_changed(
            record_id,
            event_type=PUBLICATION_WITHDRAWN,
            actor=_actor(principal),
            correlation_id=_correlation_id(),
            fact_id=withdrawal_id,
        ),
        now=now,
    )
    withdrawn = _record(connection, row)
    assert withdrawn is not None
    return withdrawn, True


def reviewable_record(
    connection: Connection, principal: Principal, record_id: UUID
) -> PublicationRecord:
    scoped = _record_scope(connection, record_id)
    if scoped is None or not _is_reviewer(principal, scoped[1]):
        raise _not_found()
    record = _record(connection, scoped[0])
    assert record is not None
    return record
