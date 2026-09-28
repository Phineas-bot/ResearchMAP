"""Reading a ResearchWork's workflow and applying authorized transitions (RM-024).

Authority follows docs/product/v1-implementation-policies.md, section 1.3, as approved on
issue #20: whoever is responsible for the current stage completes it.

Visibility, decided at query time:

- the owner, acting in a role with ``workspace.research`` for the work's department;
- Department Coordinators of the work's department;
- Faculty Administrators / Deans of the department's faculty;
- Research Administrators, once the work is completed or archived.

Everyone else, system administrators included, sees the same ``not_found`` as for a
missing work. Supervisors and examiners act only once RM-025 records their assignment,
and nobody stands in for them.

Within a visible work, an action the viewer has no authority for is ``forbidden``, and so
is any staff action on the viewer's own work: staff may act as owners of their own work,
but never review, recommend or approve it. A request based on an earlier workflow
revision conflicts, as does a reused idempotency key with different input. A refused
request writes nothing.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection

from app.governance_audit.public import record_audit
from app.identity.public import Capability, Principal
from app.organization.public import DepartmentRef, get_department
from app.research_lifecycle.events import workflow_transitioned
from app.research_lifecycle.research_works import (
    ResearchWork,
    get_research_work,
    set_work_status,
)
from app.research_lifecycle.workflows import (
    ASSIGNED_ROLES,
    HistoryEntry,
    Instance,
    Stage,
    Template,
    Transition,
    history_of,
    instance_of,
    keyed_entry,
    load_template,
    record_transition,
)
from app.system.observability import current_correlation_id
from app.system.work import append_outbox_event

Audience = Literal[
    "owner", "department_coordinator", "faculty_administrator", "research_administrator"
]
COMMENT_MIN = 10
COMMENT_MAX = 2000
# Research Administrators archive completed work and see nothing earlier.
ARCHIVAL_STATUSES: frozenset[str] = frozenset(("completed", "archived"))


class WorkflowRuleError(Exception):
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


def _not_found() -> WorkflowRuleError:
    return WorkflowRuleError("not_found", "not_found", "Resource not found.")


@dataclass(frozen=True, slots=True)
class Workflow:
    work: ResearchWork
    department: DepartmentRef
    audience: Audience
    template: Template
    instance: Instance
    history: tuple[HistoryEntry, ...]
    # The transitions this viewer may perform now.
    actions: tuple[Transition, ...]

    @property
    def current_stage(self) -> Stage:
        return self.template.stage(self.instance.current_stage_id)


def work_audience(principal: Principal, work: ResearchWork, faculty_id: UUID) -> Audience | None:
    """How the principal may see the work, or None when it must stay invisible."""
    role = principal.active_role
    if role is None:
        return None
    if (
        work.owner_user_id == principal.user_id
        and principal.can(Capability.WORKSPACE_RESEARCH)
        and role.scope.department_id == work.department_id
    ):
        return "owner"
    if (
        principal.can(Capability.WORKSPACE_DEPARTMENT)
        and role.scope.department_id == work.department_id
    ):
        return "department_coordinator"
    if principal.can(Capability.WORKSPACE_FACULTY) and role.scope.faculty_id == faculty_id:
        return "faculty_administrator"
    if (
        principal.can(Capability.WORKSPACE_RESEARCH_ADMINISTRATION)
        and work.status in ARCHIVAL_STATUSES
    ):
        return "research_administrator"
    return None


def refusal(
    principal: Principal, audience: Audience, work: ResearchWork, stage: Stage
) -> WorkflowRuleError | None:
    """Why the viewer may not perform an action leaving this stage, or None if they may."""
    responsible = stage.responsible
    if responsible is None:
        return WorkflowRuleError(
            "forbidden", "workflow_action_not_permitted", "This workflow has no further steps."
        )
    if responsible in ASSIGNED_ROLES:
        return WorkflowRuleError(
            "forbidden",
            "workflow_action_not_permitted",
            f"This step needs an assigned {responsible}. Assignments are not available yet.",
            details={"awaiting_assignment": responsible},
        )
    if responsible == "owner":
        if audience == "owner":
            return None
        return WorkflowRuleError(
            "forbidden",
            "workflow_action_not_permitted",
            "Only the researcher who owns this work can do this.",
        )
    if audience != responsible:
        return WorkflowRuleError(
            "forbidden",
            "workflow_action_not_permitted",
            "Your active role can't perform this step.",
        )
    if principal.user_id == work.owner_user_id:
        return WorkflowRuleError(
            "forbidden",
            "self_review_forbidden",
            "You can't review, recommend or approve your own work. "
            "Another authorized person must do this.",
        )
    return None


def normalize_comment(value: str | None) -> str | None:
    """Unify line endings and trim; an empty comment is no comment."""
    if value is None:
        return None
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    return text or None


def comment_problems(transition: Transition, comment: str | None) -> list[dict[str, str]]:
    if transition.comment_required and (comment is None or len(comment) < COMMENT_MIN):
        return [
            {
                "field": "comment",
                "message": f"Explain this step in at least {COMMENT_MIN} characters.",
            }
        ]
    if comment is not None and len(comment) > COMMENT_MAX:
        return [
            {
                "field": "comment",
                "message": f"Keep the comment to {COMMENT_MAX:,} characters or fewer.",
            }
        ]
    return []


def read_workflow(
    connection: Connection, principal: Principal, research_work_id: UUID, *, lock: bool = False
) -> Workflow:
    """The work's workflow as this viewer may see it; ``lock`` holds the workflow row."""
    instance = instance_of(connection, research_work_id, lock=lock)
    work = get_research_work(connection, research_work_id)
    if instance is None or work is None:
        raise _not_found()
    department = get_department(connection, work.department_id)
    assert department is not None
    audience = work_audience(principal, work, department.faculty_id)
    if audience is None:
        raise _not_found()
    template = load_template(connection, instance.template_id)
    stage = template.stage(instance.current_stage_id)
    actions = (
        ()
        if refusal(principal, audience, work, stage) is not None
        else tuple(template.leaving(stage.id))
    )
    return Workflow(
        work=work,
        department=department,
        audience=audience,
        template=template,
        instance=instance,
        history=tuple(history_of(connection, instance.id)),
        actions=actions,
    )


def _correlation_id() -> UUID:
    current = current_correlation_id()
    return UUID(current) if current is not None else uuid4()


def perform_transition(
    connection: Connection,
    principal: Principal,
    research_work_id: UUID,
    *,
    action: str,
    workflow_revision: int,
    comment: str | None,
    idempotency_key: str,
    now: datetime,
) -> tuple[Workflow, bool]:
    """Apply one authorized transition, or return the one this key already recorded.

    Returns the workflow and whether this call performed the transition.
    """
    comment = normalize_comment(comment)
    workflow = read_workflow(connection, principal, research_work_id, lock=True)
    template, instance, work = workflow.template, workflow.instance, workflow.work

    keyed = keyed_entry(connection, principal.user_id, idempotency_key)
    if keyed is not None:
        instance_id, entry = keyed
        same_request = (
            instance_id == instance.id
            and entry.transition_id is not None
            and template.transition_by_id(entry.transition_id).code == action
            and entry.revision == workflow_revision + 1
            and entry.comment == comment
        )
        if same_request:
            return workflow, False
        raise WorkflowRuleError(
            "conflict",
            "idempotency_key_reused",
            "This idempotency key was already used for a different request.",
        )

    transition = template.transition(action)
    if transition is None:
        raise WorkflowRuleError(
            "invalid",
            "transition_invalid",
            "Choose an action from this workflow.",
            details={
                "field_errors": [{"field": "action", "message": "This action is not available."}]
            },
        )
    source = template.stage(transition.from_stage_id)
    refused = refusal(principal, workflow.audience, work, source)
    if refused is not None:
        raise refused
    problems = comment_problems(transition, comment)
    if problems:
        raise WorkflowRuleError(
            "invalid",
            "transition_invalid",
            "Check the comment before continuing.",
            details={"field_errors": problems},
        )
    current = workflow.current_stage
    if workflow_revision != instance.revision:
        raise WorkflowRuleError(
            "conflict",
            "workflow_revision_changed",
            "The workflow changed after you opened it. Check the current stage and try again.",
            details={"current_revision": instance.revision, "current_stage": current.code},
        )
    if transition.from_stage_id != current.id:
        raise WorkflowRuleError(
            "conflict",
            "workflow_transition_not_allowed",
            "This action is not available at the current stage.",
            details={"current_revision": instance.revision, "current_stage": current.code},
        )

    actor_role = None if principal.active_role is None else principal.active_role.role_code
    entry = record_transition(
        connection,
        instance,
        transition,
        actor_user_id=principal.user_id,
        actor_role=actor_role,
        comment=comment,
        idempotency_key=idempotency_key,
        now=now,
    )
    target = template.stage(transition.to_stage_id)
    if target.work_status != work.status:
        set_work_status(connection, work.id, target.work_status)
    record_audit(
        connection,
        action="research_work.transitioned",
        resource_type="research_work",
        resource_id=work.id,
        actor_user_id=principal.user_id,
        actor_role=actor_role,
        occurred_at=now,
        details={
            "workflow_instance_id": str(instance.id),
            "template_id": str(template.id),
            "template_version": template.version,
            "research_type": template.research_type,
            "action": transition.code,
            "previous_stage": current.code,
            "next_stage": target.code,
            "previous_revision": instance.revision,
            "revision": entry.revision,
            "previous_work_status": work.status,
            "work_status": target.work_status,
            "department_id": str(work.department_id),
            "faculty_id": str(workflow.department.faculty_id),
            "policy_version": template.policy_version,
            "comment_recorded": comment is not None,
        },
    )
    append_outbox_event(
        connection,
        workflow_transitioned(
            research_work_id=work.id,
            instance_id=instance.id,
            template_id=template.id,
            template_version=template.version,
            action=transition.code,
            from_stage=current.code,
            to_stage=target.code,
            revision=entry.revision,
            department_id=work.department_id,
            owner_user_id=work.owner_user_id,
            actor_user_id=principal.user_id,
            occurred_at=now,
            correlation_id=_correlation_id(),
        ),
        now=now,
    )
    return read_workflow(connection, principal, research_work_id), True
