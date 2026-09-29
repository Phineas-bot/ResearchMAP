"""Workflow-linked submission requirements (RM-030), as approved on issue #22.

A workflow-template version defines what must be delivered and at which stage. Those
definitions are immutable and kept apart from the template rows. Each ResearchWork gets
one submission per requirement of its pinned template: the worker creates them when a
ResearchWork is created, and uniqueness keeps retries and races to one row.

A requirement's state is derived from the workflow when read, never stored:

- ``UPCOMING``: the workflow has not reached the requirement's stage.
- ``MISSING``: the workflow is at that stage.
- ``READY``: a version is uploaded but not submitted. Unreachable until uploads (RM-031).
- ``SUBMITTED``: the workflow left the stage through its submit transition. No file is
  attached before RM-031.
- ``CORRECTIONS_REQUESTED``: the workflow is at the stage a correction led to, and that
  correction came from a review stage mapped to this requirement.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.documents_submissions.tables import (
    requirement_corrections,
    submission_requirements,
    submissions,
)
from app.research_lifecycle.public import WorkflowProgress, workflow_progress

RequirementState = Literal["UPCOMING", "MISSING", "READY", "SUBMITTED", "CORRECTIONS_REQUESTED"]


@dataclass(frozen=True, slots=True)
class Requirement:
    id: UUID
    template_id: UUID
    stage_code: str
    code: str
    label: str
    sequence: int
    # Correction actions that reopen this requirement, keyed by their review stage.
    corrections: dict[str, str]


@dataclass(frozen=True, slots=True)
class SubmissionStatus:
    id: UUID
    research_work_id: UUID
    requirement: Requirement
    stage_name: str
    state: RequirementState
    # When the workflow last left the requirement's stage through its submit transition.
    submitted_at: datetime | None
    # The review stage whose correction request reopened it.
    corrections_from: str | None
    is_next: bool


@dataclass(frozen=True, slots=True)
class Deliverables:
    # False while the worker has yet to create the work's submissions.
    prepared: bool
    items: tuple[SubmissionStatus, ...]


class RequirementsUnavailable(RuntimeError):
    """A ResearchWork has no workflow yet; the outbox relay retries."""


def requirements_for(connection: Connection, template_id: UUID) -> list[Requirement]:
    rows = connection.execute(
        select(submission_requirements)
        .where(submission_requirements.c.template_id == template_id)
        .order_by(submission_requirements.c.sequence)
    ).mappings()
    definitions = list(rows)
    corrections: dict[UUID, dict[str, str]] = {row["id"]: {} for row in definitions}
    for row in connection.execute(
        select(requirement_corrections).where(requirement_corrections.c.template_id == template_id)
    ).mappings():
        corrections[row["requirement_id"]][row["review_stage_code"]] = row["correction_action"]
    return [_requirement(row, corrections[row["id"]]) for row in definitions]


def _requirement(row: RowMapping, corrections: dict[str, str]) -> Requirement:
    return Requirement(
        id=row["id"],
        template_id=row["template_id"],
        stage_code=row["stage_code"],
        code=row["code"],
        label=row["label"],
        sequence=row["sequence"],
        corrections=corrections,
    )


def materialize(connection: Connection, research_work_id: UUID, *, now: datetime) -> int:
    """Create the work's missing submissions from its pinned template; returns how many."""
    progress = workflow_progress(connection, research_work_id)
    if progress is None:
        raise RequirementsUnavailable(f"ResearchWork {research_work_id} has no workflow.")
    created = 0
    for requirement in requirements_for(connection, progress.template_id):
        result = connection.execute(
            postgres_insert(submissions)
            .values(
                id=uuid4(),
                research_work_id=research_work_id,
                requirement_definition_id=requirement.id,
                created_at=now,
            )
            .on_conflict_do_nothing(
                index_elements=["research_work_id", "requirement_definition_id"]
            )
            .returning(submissions.c.id)
        )
        created += len(result.all())
    return created


def state_of(
    requirement: Requirement, progress: WorkflowProgress
) -> tuple[RequirementState, datetime | None, str | None]:
    """The requirement's state, when it was last submitted, and any correction's source."""
    left = [step for step in progress.steps if step.from_stage == requirement.stage_code]
    submitted_at = left[-1].occurred_at if left else None
    latest = progress.steps[-1]
    # The step that led to the current stage was this requirement's correction request.
    if latest.from_stage is not None and requirement.corrections.get(latest.from_stage) == (
        latest.action
    ):
        return "CORRECTIONS_REQUESTED", submitted_at, latest.from_stage
    if progress.current_stage == requirement.stage_code:
        return "MISSING", submitted_at, None
    if submitted_at is not None:
        return "SUBMITTED", submitted_at, None
    return "UPCOMING", None, None


def deliverables(connection: Connection, research_work_id: UUID) -> Deliverables:
    """The work's submissions with their states; the caller has checked access."""
    progress = workflow_progress(connection, research_work_id)
    if progress is None:
        return Deliverables(prepared=False, items=())
    requirements = {item.id: item for item in requirements_for(connection, progress.template_id)}
    rows = connection.execute(
        select(submissions).where(submissions.c.research_work_id == research_work_id)
    ).mappings()
    stored = {row["requirement_definition_id"]: row for row in rows}
    items: list[SubmissionStatus] = []
    next_found = False
    for requirement in sorted(requirements.values(), key=lambda item: item.sequence):
        row = stored.get(requirement.id)
        if row is None:
            continue
        state, submitted_at, source = state_of(requirement, progress)
        is_next = not next_found and state in ("MISSING", "CORRECTIONS_REQUESTED")
        next_found = next_found or is_next
        items.append(
            SubmissionStatus(
                id=row["id"],
                research_work_id=research_work_id,
                requirement=requirement,
                stage_name=progress.stage_names.get(requirement.stage_code, requirement.stage_code),
                state=state,
                submitted_at=submitted_at,
                corrections_from=None
                if source is None
                else progress.stage_names.get(source, source),
                is_next=is_next,
            )
        )
    return Deliverables(prepared=len(stored) >= len(requirements), items=tuple(items))


def submission_work(connection: Connection, submission_id: UUID) -> UUID | None:
    """The ResearchWork a submission belongs to, if it exists."""
    return connection.execute(
        select(submissions.c.research_work_id).where(submissions.c.id == submission_id)
    ).scalar_one_or_none()
