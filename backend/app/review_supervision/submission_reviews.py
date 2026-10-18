"""Exact-version academic review cases and append-only decisions (RM-041)."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, select
from sqlalchemy.exc import IntegrityError

from app.documents_submissions.events import SUBMISSION_VERSION_SUBMITTED
from app.documents_submissions.public import (
    ReviewSource,
    review_source_at_revision,
    review_source_for_review_revision,
    visible_review_source,
)
from app.governance_audit.public import record_audit
from app.identity.public import Principal
from app.quality_integrity.public import (
    ComplianceEvidence,
    SimilarityEvidence,
    compliance_evidence,
    similarity_evidence,
)
from app.research_lifecycle.events import WORKFLOW_TRANSITIONED
from app.research_lifecycle.public import (
    ReviewContext,
    SemesterFilter,
    review_context_at_revision,
)
from app.review_supervision.events import submission_review_decided
from app.review_supervision.tables import (
    submission_review_cases,
    submission_review_decisions,
)
from app.system.observability import current_correlation_id
from app.system.work import OutboxEvent, OutboxHandler, append_outbox_event

Outcome = Literal["APPROVE", "REQUEST_CORRECTIONS", "ESCALATE"]
CaseStatus = Literal["OPEN", "ESCALATED", "DECIDED"]
TRANSITIONS: dict[str, dict[str, str]] = {
    "SUPERVISOR_REVIEW": {
        "APPROVE": "RECOMMEND_FINAL_SUBMISSION",
        "REQUEST_CORRECTIONS": "REQUEST_SUPERVISOR_CORRECTIONS",
    },
    "EXAMINER_REVIEW": {
        "APPROVE": "RECOMMEND_APPROVAL",
        "REQUEST_CORRECTIONS": "REQUEST_EXAMINER_CORRECTIONS",
    },
    "FINAL_REVIEW": {
        "APPROVE": "GIVE_FINAL_APPROVAL",
        "REQUEST_CORRECTIONS": "REQUEST_FINAL_CORRECTIONS",
    },
    "FINAL_APPROVAL": {
        "APPROVE": "GIVE_FINAL_APPROVAL",
        "REQUEST_CORRECTIONS": "REQUEST_FINAL_CORRECTIONS",
    },
    "FACULTY_REVIEW": {
        "APPROVE": "APPROVE",
        "REQUEST_CORRECTIONS": "REQUEST_FACULTY_CORRECTIONS",
    },
}


class ReviewRuleError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = dict(details or {})


@dataclass(frozen=True, slots=True)
class ReviewDecision:
    id: UUID
    review_case_id: UUID
    sequence: int
    outcome: str
    rationale: str
    actor_user_id: UUID
    actor_role: str
    workflow_transition: str | None
    workflow_revision_before: int
    workflow_revision_after: int | None
    evidence_snapshot: dict[str, Any]
    decided_at: datetime


@dataclass(frozen=True, slots=True)
class ReviewCase:
    id: UUID
    source: ReviewSource
    context: ReviewContext
    created_at: datetime
    status: CaseStatus
    decisions: tuple[ReviewDecision, ...]
    compliance: ComplianceEvidence
    similarity: SimilarityEvidence
    can_decide: bool


def _decision(row: RowMapping) -> ReviewDecision:
    return ReviewDecision(
        id=row["id"],
        review_case_id=row["review_case_id"],
        sequence=row["sequence"],
        outcome=row["outcome"],
        rationale=row["rationale"],
        actor_user_id=row["actor_user_id"],
        actor_role=row["actor_role"],
        workflow_transition=row["workflow_transition"],
        workflow_revision_before=row["workflow_revision_before"],
        workflow_revision_after=row["workflow_revision_after"],
        evidence_snapshot=dict(row["evidence_snapshot"]),
        decided_at=row["decided_at"],
    )


def _decisions(connection: Connection, case_id: UUID) -> tuple[ReviewDecision, ...]:
    rows = connection.execute(
        select(submission_review_decisions)
        .where(submission_review_decisions.c.review_case_id == case_id)
        .order_by(submission_review_decisions.c.sequence)
    ).mappings()
    return tuple(_decision(row) for row in rows)


def _status(decisions: tuple[ReviewDecision, ...]) -> CaseStatus:
    if not decisions:
        return "OPEN"
    return "ESCALATED" if decisions[-1].outcome == "ESCALATE" else "DECIDED"


def _authority(
    principal: Principal, context: ReviewContext, status: CaseStatus
) -> tuple[bool, UUID | None]:
    if principal.user_id == context.owner_user_id or principal.active_role is None:
        return False, None
    if (
        context.current_revision != context.workflow_revision
        or context.current_stage != context.stage
    ):
        return False, None
    role = principal.active_role
    faculty_governor = (
        role.role_code == "faculty_administrator" and role.scope.faculty_id == context.faculty_id
    )
    if status == "ESCALATED":
        return faculty_governor, None
    if context.responsible == "faculty_administrator":
        return faculty_governor, None
    # The assigned supervisor or examiner decides, acting in the Supervisor role: supervisors
    # also examine (RM-100). The case names the exact assignment, so holding the other
    # position on the work grants nothing here.
    assigned = (
        context.assigned_user_id == principal.user_id
        and role.role_code == "supervisor"
        and role.scope.department_id == context.department_id
    )
    return assigned, context.assignment_id if assigned else None


def _read_case(
    connection: Connection,
    principal: Principal,
    row: RowMapping,
    *,
    now: datetime,
    examiner_only: bool = False,
) -> ReviewCase | None:
    """The case when the principal may read it; ``examiner_only`` admits its assigned
    supervisor or examiner alone, not the faculty administrator."""
    visible = visible_review_source(connection, principal, row["submission_binding_id"], now=now)
    context = review_context_at_revision(
        connection, row["research_work_id"], row["workflow_revision"], now=now
    )
    if visible is None or context is None:
        return None
    source, access = visible
    decisions = _decisions(connection, row["id"])
    status = _status(decisions)
    can_decide, _assignment = _authority(principal, context, status)
    faculty_reader = access.audience == "faculty_administrator"
    assigned_reader = context.assigned_user_id == principal.user_id and access.audience in {
        "supervisor",
        "examiner",
    }
    if not assigned_reader and (examiner_only or not faculty_reader):
        return None
    return ReviewCase(
        id=row["id"],
        source=source,
        context=context,
        created_at=row["created_at"],
        status=status,
        decisions=decisions,
        compliance=compliance_evidence(connection, source.submission_version_id),
        similarity=similarity_evidence(
            connection, principal, source.submission_version_id, now=now
        ),
        can_decide=can_decide and status != "DECIDED",
    )


def get_case(
    connection: Connection,
    principal: Principal,
    case_id: UUID,
    *,
    now: datetime,
    lock: bool = False,
    examiner_only: bool = False,
) -> ReviewCase:
    statement = select(submission_review_cases).where(submission_review_cases.c.id == case_id)
    if lock:
        statement = statement.with_for_update()
    row = connection.execute(statement).mappings().first()
    found = (
        None
        if row is None
        else _read_case(connection, principal, row, now=now, examiner_only=examiner_only)
    )
    if found is None:
        raise ReviewRuleError(404, "not_found", "The review case was not found.")
    return found


def list_cases(
    connection: Connection,
    principal: Principal,
    *,
    now: datetime,
    research_type: str | None = None,
    semester: SemesterFilter = None,
) -> list[ReviewCase]:
    """Visible cases, newest first; RM-105 narrows them by research type and semester."""
    rows = connection.execute(
        select(submission_review_cases).order_by(
            submission_review_cases.c.created_at.desc(), submission_review_cases.c.id.desc()
        )
    ).mappings()
    cases = [case for row in rows if (case := _read_case(connection, principal, row, now=now))]
    return [
        case
        for case in cases
        if (research_type is None or case.context.research_type == research_type)
        and (
            semester is None
            or (
                case.context.semester_id is None
                if semester == "none"
                else case.context.semester_id == semester
            )
        )
    ]


def create_case_from_event(connection: Connection, event: OutboxEvent) -> None:
    """Idempotently attach an exact version whenever a review stage is entered."""
    work_id = UUID(str(event.payload["research_work_id"]))
    if event.event_type == SUBMISSION_VERSION_SUBMITTED:
        revision = int(event.payload["workflow_revision"])
        occurred_at = datetime.fromisoformat(str(event.payload["submitted_at"]))
        source = review_source_at_revision(connection, work_id, revision)
    else:
        revision = int(event.payload["revision"])
        occurred_at = datetime.fromisoformat(str(event.payload["occurred_at"]))
        source = review_source_for_review_revision(connection, work_id, revision)
    context = review_context_at_revision(connection, work_id, revision, now=occurred_at)
    if source is None or context is None or context.stage not in TRANSITIONS:
        return
    existing = connection.execute(
        select(submission_review_cases.c.id).where(
            submission_review_cases.c.submission_binding_id == source.submission_binding_id,
            submission_review_cases.c.workflow_revision == revision,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return
    try:
        with connection.begin_nested():
            connection.execute(
                submission_review_cases.insert().values(
                    id=uuid4(),
                    submission_binding_id=source.submission_binding_id,
                    submission_version_id=source.submission_version_id,
                    submission_id=source.submission_id,
                    research_work_id=source.research_work_id,
                    workflow_instance_id=context.workflow_instance_id,
                    workflow_revision=context.workflow_revision,
                    workflow_stage=context.stage,
                    responsible_role=context.responsible,
                    initial_assignment_id=context.assignment_id,
                    initial_reviewer_user_id=context.assigned_user_id,
                    created_at=occurred_at,
                )
            )
    except IntegrityError:
        # A concurrent duplicate event created the same binding's case.
        if (
            connection.execute(
                select(submission_review_cases.c.id).where(
                    submission_review_cases.c.submission_binding_id == source.submission_binding_id,
                    submission_review_cases.c.workflow_revision == revision,
                )
            ).scalar_one_or_none()
            is None
        ):
            raise


def _snapshot(case: ReviewCase) -> dict[str, Any]:
    compliance = case.compliance
    similarity = case.similarity
    return {
        "source_version": {
            "id": str(case.source.submission_version_id),
            "sha256": case.source.sha256,
            "workflow_revision": case.source.workflow_revision,
        },
        "compliance": {
            "status": compliance.status,
            "reason": compliance.reason,
            "run_id": None if compliance.run_id is None else str(compliance.run_id),
            "run_status": compliance.run_status,
            "standard_version_id": None
            if compliance.standard_version_id is None
            else str(compliance.standard_version_id),
            "findings": list(compliance.findings),
        },
        "similarity": {
            "status": similarity.status,
            "reason": similarity.reason,
            "report_id": None if similarity.report_id is None else str(similarity.report_id),
            "run_status": similarity.run_status,
            "corpus_version_id": None
            if similarity.corpus_version_id is None
            else str(similarity.corpus_version_id),
            "corpus_definition": similarity.corpus_definition,
            "corpus_digest": similarity.corpus_digest,
            "algorithm_version": similarity.algorithm_version,
            "configuration_digest": similarity.configuration_digest,
            "exclusions": similarity.exclusions,
            # Decision provenance contains immutable identifiers and coordinates,
            # never extracted document content.
            "matches": [
                {
                    "ordinal": item["ordinal"],
                    "score": item["score"],
                    "target_chunk_id": item["target_chunk_id"],
                    "source_chunk_id": item["source_chunk_id"],
                    "source_submission_version_id": item["source_submission_version_id"],
                    "target_coordinates": item["target_coordinates"],
                    "source_coordinates": item["source_coordinates"],
                }
                for item in similarity.matches
            ],
        },
        "ai_risk": {"status": "UNAVAILABLE", "reason": "NOT_IMPLEMENTED"},
        "combined_score": None,
    }


def _normalized_rationale(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()


def _idempotent_decision(
    connection: Connection,
    principal: Principal,
    case_id: UUID,
    outcome: Outcome,
    rationale: str,
    workflow_revision: int,
    idempotency_key: str,
) -> ReviewDecision | None:
    keyed = (
        connection.execute(
            select(submission_review_decisions).where(
                submission_review_decisions.c.actor_user_id == principal.user_id,
                submission_review_decisions.c.idempotency_key == idempotency_key,
            )
        )
        .mappings()
        .first()
    )
    if keyed is None:
        return None
    if (
        keyed["review_case_id"] == case_id
        and keyed["outcome"] == outcome
        and keyed["rationale"] == rationale
        and keyed["workflow_revision_before"] == workflow_revision
    ):
        return _decision(keyed)
    raise ReviewRuleError(
        409,
        "idempotency_key_reused",
        "This idempotency key was already used for a different request.",
    )


def decide(
    connection: Connection,
    principal: Principal,
    case_id: UUID,
    *,
    outcome: Outcome,
    rationale: str,
    workflow_revision: int,
    idempotency_key: str,
    now: datetime,
) -> tuple[ReviewDecision, bool]:
    rationale = _normalized_rationale(rationale)
    keyed = _idempotent_decision(
        connection,
        principal,
        case_id,
        outcome,
        rationale,
        workflow_revision,
        idempotency_key,
    )
    if keyed is not None:
        return keyed, False
    if not 10 <= len(rationale) <= 2000:
        raise ReviewRuleError(
            422,
            "review_decision_invalid",
            "Check the rationale before continuing.",
            {"field_errors": [{"field": "rationale", "message": "Use 10 to 2,000 characters."}]},
        )
    case = get_case(connection, principal, case_id, now=now, lock=True)
    # A concurrent identical request may have committed while this one waited for
    # the case lock. Re-read the key before interpreting the now-terminal case.
    keyed = _idempotent_decision(
        connection,
        principal,
        case_id,
        outcome,
        rationale,
        workflow_revision,
        idempotency_key,
    )
    if keyed is not None:
        return keyed, False
    if case.status == "DECIDED":
        raise ReviewRuleError(409, "review_already_decided", "This review is already decided.")
    authorized, assignment_id = _authority(principal, case.context, case.status)
    if not authorized:
        raise ReviewRuleError(403, "forbidden", "You cannot decide this review.")
    if workflow_revision != case.context.current_revision:
        raise ReviewRuleError(
            409,
            "workflow_revision_changed",
            "The workflow changed after you opened this review.",
            {"current_revision": case.context.current_revision},
        )
    if case.status == "ESCALATED" and outcome == "ESCALATE":
        raise ReviewRuleError(409, "review_already_escalated", "This review is already escalated.")

    transition: str | None = None
    revision_after: int | None = None
    sequence = 2 if case.status == "ESCALATED" else 1
    if outcome != "ESCALATE":
        transition = TRANSITIONS[case.context.stage][outcome]
        if case.status == "ESCALATED":
            # The dedicated lifecycle entry point verifies this exact escalated case.
            from app.research_lifecycle.public import resolve_escalated_review_step

            revision_after = resolve_escalated_review_step(
                connection,
                principal,
                case_id,
                case.context.research_work_id,
                action=transition,
                workflow_revision=workflow_revision,
                comment=rationale,
                idempotency_key=f"review:{idempotency_key}",
                now=now,
            )
        else:
            from app.research_lifecycle.public import perform_submission_review_step

            revision_after = perform_submission_review_step(
                connection,
                principal,
                case_id,
                case.context.research_work_id,
                action=transition,
                workflow_revision=workflow_revision,
                comment=rationale,
                idempotency_key=f"review:{idempotency_key}",
                now=now,
            )

    decision_id = uuid4()
    actor_role = principal.active_role.role_code if principal.active_role else "unknown"
    snapshot = _snapshot(case)
    connection.execute(
        submission_review_decisions.insert().values(
            id=decision_id,
            review_case_id=case.id,
            sequence=sequence,
            outcome=outcome,
            rationale=rationale,
            actor_user_id=principal.user_id,
            actor_role=actor_role,
            authorized_assignment_id=assignment_id,
            workflow_transition=transition,
            workflow_revision_before=workflow_revision,
            workflow_revision_after=revision_after,
            evidence_snapshot=snapshot,
            idempotency_key=idempotency_key,
            decided_at=now,
        )
    )
    next_status = "ESCALATED" if outcome == "ESCALATE" else "DECIDED"
    record_audit(
        connection,
        action="submission_review.decided",
        resource_type="submission_review_case",
        resource_id=case.id,
        actor_user_id=principal.user_id,
        actor_role=actor_role,
        occurred_at=now,
        details={
            "decision_id": str(decision_id),
            "outcome": outcome,
            "case_status": next_status,
            "research_work_id": str(case.context.research_work_id),
            "submission_version_id": str(case.source.submission_version_id),
            "workflow_transition": transition,
            "workflow_revision_before": workflow_revision,
            "workflow_revision_after": revision_after,
            "rationale_recorded": True,
        },
    )
    correlation = current_correlation_id()
    append_outbox_event(
        connection,
        submission_review_decided(
            decision_id=decision_id,
            review_case_id=case.id,
            research_work_id=case.context.research_work_id,
            submission_version_id=case.source.submission_version_id,
            faculty_id=case.context.faculty_id,
            owner_user_id=case.context.owner_user_id,
            outcome=outcome,
            case_status=next_status,
            actor_user_id=principal.user_id,
            decided_at=now,
            correlation_id=UUID(correlation) if correlation else uuid4(),
        ),
        now=now,
    )
    row = (
        connection.execute(
            select(submission_review_decisions).where(
                submission_review_decisions.c.id == decision_id
            )
        )
        .mappings()
        .one()
    )
    return _decision(row), True


def submission_review_outbox_handlers() -> dict[str, OutboxHandler]:
    return {
        SUBMISSION_VERSION_SUBMITTED: create_case_from_event,
        WORKFLOW_TRANSITIONED: create_case_from_event,
    }


__all__ = [
    "ReviewCase",
    "ReviewDecision",
    "ReviewRuleError",
    "decide",
    "get_case",
    "list_cases",
    "submission_review_outbox_handlers",
]
