"""Narrow contracts other modules may use from review supervision."""

from datetime import datetime
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from sqlalchemy import Connection, select

from app.review_supervision.tables import (
    submission_review_cases,
    submission_review_decisions,
)

if TYPE_CHECKING:
    from app.documents_submissions.public import ReviewSource
    from app.identity.public import Principal

ReviewCaseState = Literal["OPEN", "ESCALATED", "DECIDED"]


def review_case_state(
    connection: Connection,
    case_id: UUID,
    research_work_id: UUID,
    workflow_revision: int,
    workflow_stage: str,
) -> ReviewCaseState | None:
    """Return the state of one exact case, or None when its binding does not match."""
    case = (
        connection.execute(
            select(
                submission_review_cases.c.research_work_id,
                submission_review_cases.c.workflow_revision,
                submission_review_cases.c.workflow_stage,
            ).where(submission_review_cases.c.id == case_id)
        )
        .mappings()
        .first()
    )
    if (
        case is None
        or case["research_work_id"] != research_work_id
        or case["workflow_revision"] != workflow_revision
        or case["workflow_stage"] != workflow_stage
    ):
        return None
    latest = connection.execute(
        select(submission_review_decisions.c.outcome)
        .where(submission_review_decisions.c.review_case_id == case_id)
        .order_by(submission_review_decisions.c.sequence.desc())
        .limit(1)
    ).scalar_one_or_none()
    if latest is None:
        return "OPEN"
    return "ESCALATED" if latest == "ESCALATE" else "DECIDED"


def is_open_escalation(
    connection: Connection,
    case_id: UUID,
    research_work_id: UUID,
    workflow_revision: int,
    workflow_stage: str,
) -> bool:
    """Verify the exact case is escalated and has not already been resolved."""
    return (
        review_case_state(connection, case_id, research_work_id, workflow_revision, workflow_stage)
        == "ESCALATED"
    )


def examined_review_source(
    connection: Connection, principal: "Principal", case_id: UUID, *, now: datetime
) -> "ReviewSource | None":
    """The exact version a review case examines, for the person examining it.

    RM-119 (ADR-020): only the case's assigned supervisor or examiner. Everyone else,
    including the faculty administrator who may read an escalated case, gets None, as for
    a missing case.
    """
    # Imported here: the case module depends on modules that may depend on this one.
    from app.review_supervision.submission_reviews import ReviewRuleError, get_case

    try:
        return get_case(connection, principal, case_id, now=now, examiner_only=True).source
    except ReviewRuleError:
        return None


__all__ = [
    "ReviewCaseState",
    "is_open_escalation",
    "examined_review_source",
    "review_case_state",
]
