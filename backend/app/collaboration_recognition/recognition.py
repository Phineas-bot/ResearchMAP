"""Verified recognition of research achievement (RM-061).

Recognition records an institutional achievement with its basis: a category, a title,
the awarding body, the date of the achievement and a required evidence summary, with
who verified it, in which role, and when (approved decisions D2 and D3). It is never a
grade, score, rank, star count or repository-activity measure, and no automated
process can create one.

A Department Coordinator of the work's department or a Faculty Administrator / Dean of
its faculty records recognition, unless they take part in the work. Anyone who may see
the work sees its recognition; no one else learns that it exists. A record is never
edited: a mistaken one is revoked once, with a reason, and stays in the history.
"""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, select, update
from sqlalchemy.exc import IntegrityError

from app.collaboration_recognition.collaboration import OutputReference, Person
from app.collaboration_recognition.events import (
    RECOGNITION_GRANTED,
    RECOGNITION_REVOKED,
    recognition_event,
)
from app.collaboration_recognition.rules import (
    EngagementRuleError,
    actor_role,
    correlation_id,
    field_error,
    idempotency_key_reused,
    not_found,
)
from app.collaboration_recognition.tables import recognitions
from app.documents_submissions.public import output_summaries
from app.governance_audit.public import record_audit
from app.identity.public import Principal, display_names
from app.research_lifecycle.public import WorkAccess, work_access
from app.system.work import append_outbox_event

Category = Literal["AWARD", "SHOWCASE_SELECTION", "EXTERNAL_ADOPTION", "OTHER"]
RecognitionStatus = Literal["ACTIVE", "REVOKED"]
# The work audiences that verify recognition (decision D2).
VERIFYING_AUDIENCES = frozenset({"department_coordinator", "faculty_administrator"})


@dataclass(frozen=True, slots=True)
class RecognitionContent:
    category: Category
    title: str
    awarding_body: str
    achieved_on: date
    evidence_summary: str
    evidence_reference: str | None
    research_output_id: UUID | None


@dataclass(frozen=True, slots=True)
class Recognition:
    id: UUID
    research_work_id: UUID
    category: Category
    title: str
    awarding_body: str
    achieved_on: date
    evidence_summary: str
    evidence_reference: str | None
    output: OutputReference | None
    verifier: Person
    verifier_role: str
    recorded_at: datetime
    status: RecognitionStatus
    revoked_at: datetime | None
    revoked_by: Person | None
    revoked_role: str | None
    # Only verifying audiences read why a recognition was revoked.
    revocation_reason: str | None


@dataclass(frozen=True, slots=True)
class WorkRecognitions:
    research_work_id: UUID
    can_manage: bool
    items: tuple[Recognition, ...]


def _access(
    connection: Connection, principal: Principal, research_work_id: UUID, *, now: datetime
) -> WorkAccess:
    access = work_access(connection, principal, research_work_id, now=now)
    if access is None:
        raise not_found()
    return access


def _can_manage(access: WorkAccess) -> bool:
    return access.audience in VERIFYING_AUDIENCES and not access.participates


def _require_manage(access: WorkAccess) -> None:
    if access.audience not in VERIFYING_AUDIENCES:
        raise EngagementRuleError(
            "forbidden",
            "recognition_not_permitted",
            "Only a Department Coordinator or Faculty Administrator / Dean responsible "
            "for this work can record or revoke its recognition.",
        )
    if access.participates:
        raise EngagementRuleError(
            "forbidden",
            "recognition_conflict_of_interest",
            "You take part in this work, so you cannot recognize it.",
        )


def _items(
    connection: Connection, access: WorkAccess, rows: list[RowMapping]
) -> tuple[Recognition, ...]:
    people = {row["granted_by"] for row in rows} | {
        row["revoked_by"] for row in rows if row["revoked_by"] is not None
    }
    names = display_names(connection, people)
    outputs = {
        item.id: OutputReference(item.id, item.output_type, item.title)
        for item in output_summaries(connection, [access.research_work_id]).get(
            access.research_work_id, ()
        )
    }
    show_reason = access.audience in VERIFYING_AUDIENCES
    return tuple(
        Recognition(
            id=row["id"],
            research_work_id=row["research_work_id"],
            category=cast(Category, row["category"]),
            title=row["title"],
            awarding_body=row["awarding_body"],
            achieved_on=row["achieved_on"],
            evidence_summary=row["evidence_summary"],
            evidence_reference=row["evidence_reference"],
            output=None
            if row["research_output_id"] is None
            else outputs.get(row["research_output_id"]),
            verifier=Person(row["granted_by"], names.get(row["granted_by"], "")),
            verifier_role=row["granted_role"],
            recorded_at=row["granted_at"],
            status="ACTIVE" if row["revoked_at"] is None else "REVOKED",
            revoked_at=row["revoked_at"],
            revoked_by=None
            if row["revoked_by"] is None
            else Person(row["revoked_by"], names.get(row["revoked_by"], "")),
            revoked_role=row["revoked_role"],
            revocation_reason=row["revocation_reason"] if show_reason else None,
        )
        for row in rows
    )


def _one(connection: Connection, access: WorkAccess, recognition_id: UUID) -> Recognition:
    row = (
        connection.execute(select(recognitions).where(recognitions.c.id == recognition_id))
        .mappings()
        .one()
    )
    return _items(connection, access, [row])[0]


def work_recognitions(
    connection: Connection, principal: Principal, research_work_id: UUID, *, now: datetime
) -> WorkRecognitions:
    """Every recognition of a work the principal may see, newest first."""
    access = _access(connection, principal, research_work_id, now=now)
    rows = list(
        connection.execute(
            select(recognitions)
            .where(recognitions.c.research_work_id == research_work_id)
            .order_by(recognitions.c.granted_at.desc(), recognitions.c.id.desc())
        ).mappings()
    )
    return WorkRecognitions(
        research_work_id=research_work_id,
        can_manage=_can_manage(access),
        items=_items(connection, access, rows),
    )


def _same_content(row: RowMapping, content: RecognitionContent) -> bool:
    return (
        row["category"],
        row["title"],
        row["awarding_body"],
        row["achieved_on"],
        row["evidence_summary"],
        row["evidence_reference"],
        row["research_output_id"],
    ) == (
        content.category,
        content.title,
        content.awarding_body,
        content.achieved_on,
        content.evidence_summary,
        content.evidence_reference,
        content.research_output_id,
    )


def grant_recognition(
    connection: Connection,
    principal: Principal,
    research_work_id: UUID,
    content: RecognitionContent,
    *,
    idempotency_key: str,
    now: datetime,
) -> tuple[Recognition, bool]:
    """Record a verified recognition, or return the one this key already recorded."""
    access = _access(connection, principal, research_work_id, now=now)

    def stored() -> Recognition | None:
        """The recognition this key already recorded; one with other content is a conflict."""
        retry = (
            connection.execute(
                select(recognitions).where(
                    recognitions.c.granted_by == principal.user_id,
                    recognitions.c.idempotency_key == idempotency_key,
                )
            )
            .mappings()
            .first()
        )
        if retry is None:
            return None
        if retry["research_work_id"] == research_work_id and _same_content(retry, content):
            return _one(connection, access, retry["id"])
        raise idempotency_key_reused()

    existing = stored()
    if existing is not None:
        return existing, False
    _require_manage(access)
    if content.achieved_on > now.date():
        raise field_error(
            "recognition_date_invalid",
            "achieved_on",
            "Recognize an achievement that has already happened.",
        )
    outputs = output_summaries(connection, [research_work_id]).get(research_work_id, ())
    if content.research_output_id is not None and content.research_output_id not in {
        item.id for item in outputs
    }:
        raise field_error(
            "recognition_output_invalid",
            "research_output_id",
            "Choose one of this work's recorded outputs.",
        )
    recognition_id = uuid4()
    role = actor_role(principal)
    try:
        with connection.begin_nested():
            connection.execute(
                recognitions.insert().values(
                    id=recognition_id,
                    research_work_id=research_work_id,
                    research_output_id=content.research_output_id,
                    category=content.category,
                    title=content.title,
                    awarding_body=content.awarding_body,
                    achieved_on=content.achieved_on,
                    evidence_summary=content.evidence_summary,
                    evidence_reference=content.evidence_reference,
                    granted_by=principal.user_id,
                    granted_role=role,
                    granted_at=now,
                    idempotency_key=idempotency_key,
                )
            )
    except IntegrityError:
        # A concurrent grant with the same key committed first: answer with its result.
        existing = stored()
        if existing is None:
            raise
        return existing, False
    _record(connection, principal, access, recognition_id, content, "granted", now=now)
    return _one(connection, access, recognition_id), True


def _record(
    connection: Connection,
    principal: Principal,
    access: WorkAccess,
    recognition_id: UUID,
    content: RecognitionContent | RowMapping,
    verb: Literal["granted", "revoked"],
    *,
    now: datetime,
) -> None:
    """The audit record and event of a grant or revocation, without its text."""
    if isinstance(content, RecognitionContent):
        category, output_id = content.category, content.research_output_id
    else:
        category, output_id = content["category"], content["research_output_id"]
    record_audit(
        connection,
        action=f"recognition.{verb}",
        resource_type="recognition",
        resource_id=recognition_id,
        actor_user_id=principal.user_id,
        actor_role=actor_role(principal),
        occurred_at=now,
        details={
            "research_work_id": str(access.research_work_id),
            "research_output_id": None if output_id is None else str(output_id),
            "category": category,
        },
    )
    append_outbox_event(
        connection,
        recognition_event(
            RECOGNITION_GRANTED if verb == "granted" else RECOGNITION_REVOKED,
            recognition_id=recognition_id,
            research_work_id=access.research_work_id,
            research_output_id=output_id,
            category=category,
            department_id=access.department_id,
            owner_user_id=access.owner_user_id,
            verifier_user_id=principal.user_id,
            actor=actor_role(principal),
            correlation_id=correlation_id(),
            occurred_at=now,
        ),
        now=now,
    )


def revoke_recognition(
    connection: Connection,
    principal: Principal,
    recognition_id: UUID,
    *,
    reason: str,
    idempotency_key: str,
    now: datetime,
) -> tuple[Recognition, bool]:
    """Revoke a recognition once, keeping it and the reason in the history."""
    row = (
        connection.execute(
            select(recognitions).where(recognitions.c.id == recognition_id).with_for_update()
        )
        .mappings()
        .first()
    )
    if row is None:
        raise not_found()
    access = _access(connection, principal, row["research_work_id"], now=now)
    if row["revoked_at"] is not None:
        if (
            row["revoked_by"] == principal.user_id
            and row["revocation_idempotency_key"] == idempotency_key
        ):
            return _one(connection, access, recognition_id), False
        raise EngagementRuleError(
            "conflict",
            "recognition_already_revoked",
            "This recognition has already been revoked.",
        )
    _require_manage(access)
    connection.execute(
        update(recognitions)
        .where(recognitions.c.id == recognition_id)
        .values(
            revoked_at=now,
            revoked_by=principal.user_id,
            revoked_role=actor_role(principal),
            revocation_reason=reason,
            revocation_idempotency_key=idempotency_key,
        )
    )
    _record(connection, principal, access, recognition_id, row, "revoked", now=now)
    return _one(connection, access, recognition_id), True
