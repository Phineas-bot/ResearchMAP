"""Narrow contracts other modules may use from review supervision."""

from typing import Literal
from uuid import UUID

from sqlalchemy import Connection, select

from app.review_supervision.tables import (
    submission_review_cases,
    submission_review_decisions,
)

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


__all__ = ["ReviewCaseState", "is_open_escalation", "review_case_state"]
