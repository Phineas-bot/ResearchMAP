"""Workflow templates and the one workflow instance each ResearchWork follows.

Templates are versioned data (docs/product/v1-implementation-policies.md, section 1.2).
Versions arrive through reviewed data migrations and at most one per research type is
active. A workflow starts at its template's first stage and stays pinned to that
template version: a later version never rewrites it.

This module holds the persistence primitives. Authorization and the transition rules
live in ``workflow_service``.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, select, update

from app.research_lifecycle.tables import (
    workflow_history,
    workflow_instances,
    workflow_stages,
    workflow_templates,
    workflow_transition_evidence,
    workflow_transitions,
)

WorkflowRole = Literal[
    "owner",
    "supervisor",
    "examiner",
    "department_coordinator",
    "faculty_administrator",
    "research_administrator",
]
# These roles act only on work they are assigned to; assignments arrive with RM-025.
ASSIGNED_ROLES: frozenset[str] = frozenset(("supervisor", "examiner"))


@dataclass(frozen=True, slots=True)
class Stage:
    id: UUID
    code: str
    name: str
    sequence: int
    responsible: WorkflowRole | None
    work_status: str


@dataclass(frozen=True, slots=True)
class Transition:
    id: UUID
    code: str
    label: str
    from_stage_id: UUID
    to_stage_id: UUID
    comment_required: bool
    sequence: int
    # It submits a deliverable: only the submission orchestrator performs it, binding a
    # clean version in the same transaction (RM-031).
    requires_submission: bool = False


@dataclass(frozen=True, slots=True)
class Template:
    id: UUID
    research_type: str
    version: int
    name: str
    status: str
    policy_version: str
    stages: tuple[Stage, ...]
    transitions: tuple[Transition, ...]

    def stage(self, stage_id: UUID) -> Stage:
        return next(stage for stage in self.stages if stage.id == stage_id)

    def transition(self, code: str) -> Transition | None:
        return next((item for item in self.transitions if item.code == code), None)

    def transition_by_id(self, transition_id: UUID) -> Transition:
        return next(item for item in self.transitions if item.id == transition_id)

    def leaving(self, stage_id: UUID) -> list[Transition]:
        return [item for item in self.transitions if item.from_stage_id == stage_id]


@dataclass(frozen=True, slots=True)
class Instance:
    id: UUID
    research_work_id: UUID
    template_id: UUID
    current_stage_id: UUID
    revision: int
    started_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    id: UUID
    revision: int
    transition_id: UUID | None
    from_stage_id: UUID | None
    to_stage_id: UUID
    actor_user_id: UUID
    actor_role: str | None
    comment: str | None
    idempotency_key: str | None
    occurred_at: datetime


class WorkflowUnavailable(RuntimeError):
    """No active template exists for a research type; the migrations seed one for each."""


def _stage(row: RowMapping) -> Stage:
    return Stage(
        id=row["id"],
        code=row["code"],
        name=row["name"],
        sequence=row["sequence"],
        responsible=row["responsible"],
        work_status=row["work_status"],
    )


def _transition(row: RowMapping, requires_submission: bool) -> Transition:
    return Transition(
        id=row["id"],
        code=row["code"],
        label=row["label"],
        from_stage_id=row["from_stage_id"],
        to_stage_id=row["to_stage_id"],
        comment_required=row["comment_required"],
        sequence=row["sequence"],
        requires_submission=requires_submission,
    )


def _instance(row: RowMapping) -> Instance:
    return Instance(
        id=row["id"],
        research_work_id=row["research_work_id"],
        template_id=row["template_id"],
        current_stage_id=row["current_stage_id"],
        revision=row["revision"],
        started_at=row["started_at"],
        updated_at=row["updated_at"],
    )


def _entry(row: RowMapping) -> HistoryEntry:
    return HistoryEntry(
        id=row["id"],
        revision=row["revision"],
        transition_id=row["transition_id"],
        from_stage_id=row["from_stage_id"],
        to_stage_id=row["to_stage_id"],
        actor_user_id=row["actor_user_id"],
        actor_role=row["actor_role"],
        comment=row["comment"],
        idempotency_key=row["idempotency_key"],
        occurred_at=row["occurred_at"],
    )


def load_template(connection: Connection, template_id: UUID) -> Template:
    row = (
        connection.execute(select(workflow_templates).where(workflow_templates.c.id == template_id))
        .mappings()
        .one()
    )
    stages = connection.execute(
        select(workflow_stages)
        .where(workflow_stages.c.template_id == template_id)
        .order_by(workflow_stages.c.sequence)
    ).mappings()
    transitions = connection.execute(
        select(workflow_transitions)
        .where(workflow_transitions.c.template_id == template_id)
        .order_by(workflow_transitions.c.sequence)
    ).mappings()
    evidence = set(
        connection.execute(
            select(workflow_transition_evidence.c.transition_id).where(
                workflow_transition_evidence.c.template_id == template_id
            )
        ).scalars()
    )
    return Template(
        id=row["id"],
        research_type=row["research_type"],
        version=row["version"],
        name=row["name"],
        status=row["status"],
        policy_version=row["policy_version"],
        stages=tuple(_stage(item) for item in stages),
        transitions=tuple(_transition(item, item["id"] in evidence) for item in transitions),
    )


def active_template(
    connection: Connection, research_type: str, *, purpose: str = "STANDARD"
) -> Template:
    template_id = connection.execute(
        select(workflow_templates.c.id).where(
            workflow_templates.c.research_type == research_type,
            workflow_templates.c.purpose == purpose,
            workflow_templates.c.status == "active",
        )
    ).scalar_one_or_none()
    if template_id is None:
        raise WorkflowUnavailable(
            f"No active {purpose.lower()} workflow template for {research_type}."
        )
    return load_template(connection, template_id)


def start_workflow(
    connection: Connection,
    *,
    research_work_id: UUID,
    research_type: str,
    actor_user_id: UUID,
    actor_role: str | None,
    now: datetime,
    purpose: str = "STANDARD",
    start_stage_code: str | None = None,
) -> tuple[Template, Instance]:
    """Attach the research type's active template version at its first stage.

    Called in the transaction that creates the ResearchWork; the unique constraint on
    ``research_work_id`` keeps it to exactly one workflow.
    """
    template = active_template(connection, research_type, purpose=purpose)
    # An import starts at the stage its record reached; new research at the first stage.
    first = (
        template.stages[0]
        if start_stage_code is None
        else next(stage for stage in template.stages if stage.code == start_stage_code)
    )
    instance = Instance(
        id=uuid4(),
        research_work_id=research_work_id,
        template_id=template.id,
        current_stage_id=first.id,
        revision=0,
        started_at=now,
        updated_at=now,
    )
    connection.execute(
        workflow_instances.insert().values(
            id=instance.id,
            research_work_id=research_work_id,
            template_id=template.id,
            current_stage_id=first.id,
            revision=0,
            started_at=now,
            updated_at=now,
        )
    )
    connection.execute(
        workflow_history.insert().values(
            id=uuid4(),
            instance_id=instance.id,
            template_id=template.id,
            revision=0,
            to_stage_id=first.id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            occurred_at=now,
        )
    )
    return template, instance


def instance_of(
    connection: Connection, research_work_id: UUID, *, lock: bool = False
) -> Instance | None:
    """The ResearchWork's workflow; ``lock`` holds its row until the transaction ends."""
    statement = select(workflow_instances).where(
        workflow_instances.c.research_work_id == research_work_id
    )
    if lock:
        statement = statement.with_for_update()
    row = connection.execute(statement).mappings().first()
    return None if row is None else _instance(row)


def history_of(connection: Connection, instance_id: UUID) -> list[HistoryEntry]:
    """Every entry, oldest first."""
    rows = connection.execute(
        select(workflow_history)
        .where(workflow_history.c.instance_id == instance_id)
        .order_by(workflow_history.c.revision)
    ).mappings()
    return [_entry(row) for row in rows]


def keyed_entry(
    connection: Connection, actor_user_id: UUID, idempotency_key: str
) -> tuple[UUID, HistoryEntry] | None:
    """The transition an actor recorded under this key, with its workflow instance."""
    row = (
        connection.execute(
            select(workflow_history).where(
                workflow_history.c.actor_user_id == actor_user_id,
                workflow_history.c.idempotency_key == idempotency_key,
            )
        )
        .mappings()
        .first()
    )
    return None if row is None else (row["instance_id"], _entry(row))


def record_transition(
    connection: Connection,
    instance: Instance,
    transition: Transition,
    *,
    actor_user_id: UUID,
    actor_role: str | None,
    comment: str | None,
    idempotency_key: str,
    now: datetime,
) -> HistoryEntry:
    """Append the history entry and move the locked instance one revision on."""
    entry = HistoryEntry(
        id=uuid4(),
        revision=instance.revision + 1,
        transition_id=transition.id,
        from_stage_id=transition.from_stage_id,
        to_stage_id=transition.to_stage_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        comment=comment,
        idempotency_key=idempotency_key,
        occurred_at=now,
    )
    connection.execute(
        workflow_history.insert().values(
            id=entry.id,
            instance_id=instance.id,
            template_id=instance.template_id,
            revision=entry.revision,
            transition_id=entry.transition_id,
            from_stage_id=entry.from_stage_id,
            to_stage_id=entry.to_stage_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            comment=comment,
            idempotency_key=idempotency_key,
            occurred_at=now,
        )
    )
    connection.execute(
        update(workflow_instances)
        .where(workflow_instances.c.id == instance.id)
        .values(current_stage_id=transition.to_stage_id, revision=entry.revision, updated_at=now)
    )
    return entry
