"""Proposal decisions: approve, request revision or reject one exact submitted revision.

Authority follows the approved V1 policy (docs/product/v1-implementation-policies.md,
section 1.3): only an active Department Coordinator of the proposal's department
decides, never on their own proposal. This module owns the decision and changes the
proposal only through ``research_lifecycle.public``.

- A proposal the caller may not read is concealed with ``not_found``. Within a visible
  proposal, a self-decision or missing authority is ``forbidden``.
- Each submitted revision receives exactly one outcome. Repeating the same request
  (revision, actor, decision and normalized rationale) returns the recorded outcome;
  any other request for that revision conflicts.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, select

from app.governance_audit.public import record_audit
from app.identity.public import Principal, display_names
from app.organization.public import get_department
from app.research_lifecycle.public import (
    NEXT_STATUS,
    Outcome,
    ResearchWork,
    apply_proposal_decision,
    decision_target,
    proposal_audience,
    research_work_of,
)
from app.review_supervision.events import proposal_decided
from app.review_supervision.tables import proposal_decisions
from app.system.observability import current_correlation_id
from app.system.work import append_outbox_event

POLICY_VERSION = "v1-implementation-policies@2026-09-21"
RATIONALE_MIN = 10
RATIONALE_MAX = 2000

decisions = proposal_decisions


class DecisionRuleError(Exception):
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
class Decision:
    id: UUID
    proposal_id: UUID
    version_id: UUID
    version_number: int
    outcome: Outcome
    rationale: str | None
    actor_user_id: UUID
    actor_name: str
    actor_role: str
    previous_status: str
    next_status: str
    policy_version: str
    decided_at: datetime
    research_work: ResearchWork | None


def normalize_rationale(value: str | None) -> str | None:
    """Unify line endings and trim; an empty rationale is no rationale."""
    if value is None:
        return None
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    return text or None


def rationale_problems(outcome: Outcome, rationale: str | None) -> list[dict[str, str]]:
    if outcome != "approve" and (rationale is None or len(rationale) < RATIONALE_MIN):
        return [
            {
                "field": "rationale",
                "message": f"Explain the decision in at least {RATIONALE_MIN} characters.",
            }
        ]
    if rationale is not None and len(rationale) > RATIONALE_MAX:
        return [
            {
                "field": "rationale",
                "message": f"Keep the rationale to {RATIONALE_MAX:,} characters or fewer.",
            }
        ]
    return []


def _correlation_id() -> UUID:
    current = current_correlation_id()
    return UUID(current) if current is not None else uuid4()


def _decisions(connection: Connection, rows: list[RowMapping]) -> list[Decision]:
    names = display_names(connection, [row["actor_user_id"] for row in rows])
    works: dict[UUID, ResearchWork | None] = {}
    for row in rows:
        if row["decision"] == "approve" and row["proposal_id"] not in works:
            works[row["proposal_id"]] = research_work_of(connection, row["proposal_id"])
    return [
        Decision(
            id=row["id"],
            proposal_id=row["proposal_id"],
            version_id=row["proposal_version_id"],
            version_number=row["version_number"],
            outcome=row["decision"],
            rationale=row["rationale"],
            actor_user_id=row["actor_user_id"],
            actor_name=names.get(row["actor_user_id"], ""),
            actor_role=row["actor_role"],
            previous_status=row["previous_status"],
            next_status=row["next_status"],
            policy_version=row["policy_version"],
            decided_at=row["decided_at"],
            research_work=works.get(row["proposal_id"]) if row["decision"] == "approve" else None,
        )
        for row in rows
    ]


def record_decision(
    connection: Connection,
    principal: Principal,
    version_id: UUID,
    *,
    outcome: Outcome,
    rationale: str | None,
    now: datetime,
) -> tuple[Decision, bool]:
    """Record one outcome on a submitted revision. Returns it and whether it is new.

    The decision row, the proposal transition, any ResearchWork, the audit records and
    the outbox events share the caller's transaction. The proposal row stays locked
    from the lookup to the commit, so concurrent decisions are serial.
    """
    rationale = normalize_rationale(rationale)
    target = decision_target(connection, principal, version_id)
    if target is None:
        raise DecisionRuleError("not_found", "not_found", "Resource not found.")
    if target.audience != "coordinator":
        raise DecisionRuleError(
            "forbidden",
            "decision_not_permitted",
            "Only the proposal's department coordinator can record a decision.",
        )
    if target.owner_user_id == principal.user_id:
        raise DecisionRuleError(
            "forbidden", "self_decision_forbidden", "You cannot decide on your own proposal."
        )
    problems = rationale_problems(outcome, rationale)
    if problems:
        raise DecisionRuleError(
            "invalid",
            "decision_invalid",
            "Check the rationale before recording the decision.",
            details={"field_errors": problems},
        )

    existing = (
        connection.execute(select(decisions).where(decisions.c.proposal_version_id == version_id))
        .mappings()
        .first()
    )
    if existing is not None:
        same_request = (
            existing["actor_user_id"] == principal.user_id
            and existing["decision"] == outcome
            and existing["rationale"] == rationale
        )
        if same_request:
            return _decisions(connection, [existing])[0], False
        raise DecisionRuleError(
            "conflict",
            "proposal_already_decided",
            "This revision already has a recorded decision.",
        )
    if target.status != "submitted" or target.submitted_version_id != version_id:
        raise DecisionRuleError(
            "conflict", "revision_not_under_review", "This revision is not awaiting a decision."
        )

    department = get_department(connection, target.department_id)
    assert department is not None and principal.active_role is not None
    decision_id = uuid4()
    next_status = NEXT_STATUS[outcome]
    connection.execute(
        decisions.insert().values(
            id=decision_id,
            proposal_id=target.proposal_id,
            proposal_version_id=version_id,
            version_number=target.version_number,
            decision=outcome,
            rationale=rationale,
            actor_user_id=principal.user_id,
            actor_role=principal.active_role.role_code,
            department_id=department.id,
            faculty_id=department.faculty_id,
            previous_status=target.status,
            next_status=next_status,
            policy_version=POLICY_VERSION,
            decided_at=now,
        )
    )
    work = apply_proposal_decision(
        connection,
        target,
        outcome=outcome,
        decision_id=decision_id,
        actor=principal,
        policy_version=POLICY_VERSION,
        now=now,
    )
    record_audit(
        connection,
        action="proposal.decided",
        resource_type="research_proposal",
        resource_id=target.proposal_id,
        actor_user_id=principal.user_id,
        actor_role=principal.active_role.role_code,
        occurred_at=now,
        details={
            "decision_id": str(decision_id),
            "decision": outcome,
            "version_id": str(version_id),
            "version_number": target.version_number,
            "previous_status": target.status,
            "next_status": next_status,
            "department_id": str(department.id),
            "faculty_id": str(department.faculty_id),
            "policy_version": POLICY_VERSION,
            "rationale_recorded": rationale is not None,
            "research_work_id": None if work is None else str(work.id),
        },
    )
    append_outbox_event(
        connection,
        proposal_decided(
            decision_id=decision_id,
            proposal_id=target.proposal_id,
            version_id=version_id,
            version_number=target.version_number,
            decision=outcome,
            next_status=next_status,
            department_id=department.id,
            owner_user_id=target.owner_user_id,
            research_work_id=None if work is None else work.id,
            actor_user_id=principal.user_id,
            decided_at=now,
            correlation_id=_correlation_id(),
        ),
        now=now,
    )
    row = (
        connection.execute(select(decisions).where(decisions.c.id == decision_id)).mappings().one()
    )
    return _decisions(connection, [row])[0], True


def list_decisions(
    connection: Connection, principal: Principal, proposal_id: UUID
) -> list[Decision]:
    """Every decision on a proposal, newest first, for its owner and its coordinators."""
    if proposal_audience(connection, principal, proposal_id) is None:
        raise DecisionRuleError("not_found", "not_found", "Resource not found.")
    rows = list(
        connection.execute(
            select(decisions)
            .where(decisions.c.proposal_id == proposal_id)
            .order_by(decisions.c.decided_at.desc(), decisions.c.id)
        ).mappings()
    )
    return _decisions(connection, rows)
