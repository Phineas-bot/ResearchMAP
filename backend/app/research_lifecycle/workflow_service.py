"""Reading a ResearchWork's workflow and applying authorized transitions (RM-024, RM-025).

Authority follows docs/product/v1-implementation-policies.md, section 1.3, as approved on
issues #20 and #21: whoever is responsible for the current stage completes it. Who may
see a work is decided in ``access``; everyone else gets the same ``not_found`` as for a
missing work.

Supervisor and examiner stages need an eligible assignee: an unended assignment whose
holder has the matching role in the work's department now. Only that person, acting in
that role, performs the stage's transitions, and nobody stands in for them.

Within a visible work, an action the viewer has no authority for is ``forbidden``, and so
is any staff action on the viewer's own work: staff may act as owners of their own work,
but never review, recommend or approve it. A request based on an earlier workflow
revision conflicts, as does a reused idempotency key with different input. A refused
request writes nothing.

A transition that submits a deliverable needs a clean file (RM-031, issue #23). Only a
caller that supplies a ``SubmissionEvidence`` binder performs it; the binder runs in the
same transaction after the step is recorded, so the step and its bound version commit or
roll back together. Without a binder such a transition conflicts, whoever asks.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection

from app.governance_audit.public import record_audit
from app.identity.public import Principal
from app.organization.public import DepartmentRef, get_department
from app.research_lifecycle.access import Audience, assigned_positions, work_audience
from app.research_lifecycle.contracts import SubmissionEvidence, SubmissionStep
from app.research_lifecycle.events import workflow_transitioned
from app.research_lifecycle.research_works import (
    ResearchWork,
    get_research_work,
    set_work_status,
)
from app.research_lifecycle.team import Team, load_team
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

COMMENT_MIN = 10
COMMENT_MAX = 2000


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
    team: Team
    template: Template
    instance: Instance
    history: tuple[HistoryEntry, ...]
    # The transitions this viewer may perform now.
    actions: tuple[Transition, ...]

    @property
    def current_stage(self) -> Stage:
        return self.template.stage(self.instance.current_stage_id)

    @property
    def awaiting_assignment(self) -> bool:
        """The current stage needs a supervisor or examiner and has no eligible one."""
        responsible = self.current_stage.responsible
        return responsible in ASSIGNED_ROLES and self.team.eligible_assignment(responsible) is None


def refusal(
    principal: Principal, audience: Audience, work: ResearchWork, team: Team, stage: Stage
) -> WorkflowRuleError | None:
    """Why the viewer may not perform an action leaving this stage, or None if they may."""
    responsible = stage.responsible
    if responsible is None:
        return WorkflowRuleError(
            "forbidden", "workflow_action_not_permitted", "This workflow has no further steps."
        )
    if responsible in ASSIGNED_ROLES and team.eligible_assignment(responsible) is None:
        return WorkflowRuleError(
            "forbidden",
            "workflow_action_not_permitted",
            f"This step needs an assigned {responsible}, and none is assigned.",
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
    # An assigned stage needs that exact position; one person may hold both (RM-100).
    acts = (
        responsible in assigned_positions(principal, work, team)
        if responsible in ASSIGNED_ROLES
        else audience == responsible
    )
    if not acts:
        return WorkflowRuleError(
            "forbidden",
            "workflow_action_not_permitted",
            f"Only the assigned {responsible} can do this."
            if responsible in ASSIGNED_ROLES
            else "Your active role can't perform this step.",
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
    connection: Connection,
    principal: Principal,
    research_work_id: UUID,
    *,
    now: datetime,
    lock: bool = False,
) -> Workflow:
    """The work's workflow as this viewer may see it; ``lock`` holds the workflow row."""
    instance = instance_of(connection, research_work_id, lock=lock)
    work = get_research_work(connection, research_work_id)
    if instance is None or work is None:
        raise _not_found()
    department = get_department(connection, work.department_id)
    assert department is not None
    team = load_team(connection, work.id, work.department_id, now=now)
    audience = work_audience(principal, work, department.faculty_id, team)
    if audience is None:
        raise _not_found()
    template = load_template(connection, instance.template_id)
    stage = template.stage(instance.current_stage_id)
    actions = (
        ()
        if refusal(principal, audience, work, team, stage) is not None
        else tuple(template.leaving(stage.id))
    )
    return Workflow(
        work=work,
        department=department,
        audience=audience,
        team=team,
        template=template,
        instance=instance,
        history=tuple(history_of(connection, instance.id)),
        actions=actions,
    )


def _correlation_id() -> UUID:
    current = current_correlation_id()
    return UUID(current) if current is not None else uuid4()


def _perform_transition(
    connection: Connection,
    principal: Principal,
    research_work_id: UUID,
    *,
    action: str,
    workflow_revision: int,
    comment: str | None,
    idempotency_key: str,
    now: datetime,
    evidence: SubmissionEvidence | None = None,
    review_case_id: UUID | None = None,
    escalated_review: bool = False,
) -> tuple[Workflow, bool]:
    """Apply one authorized transition, or return the one this key already recorded.

    Returns the workflow and whether this call performed the transition. ``evidence``
    binds the file a submission transition submits; see the module notes.
    """
    comment = normalize_comment(comment)
    workflow = read_workflow(connection, principal, research_work_id, now=now, lock=True)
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
    refused = (
        None
        if escalated_review
        else refusal(principal, workflow.audience, work, workflow.team, source)
    )
    if refused is not None:
        raise refused
    if evidence is not None and not transition.requires_submission:
        raise WorkflowRuleError(
            "invalid",
            "transition_invalid",
            "This action doesn't submit a file.",
            details={
                "field_errors": [
                    {"field": "action", "message": "This action doesn't submit a file."}
                ]
            },
        )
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
    if (
        source.responsible in {"supervisor", "examiner", "faculty_administrator"}
        and review_case_id is None
    ):
        raise WorkflowRuleError(
            "conflict",
            "review_decision_required",
            "Record this action from the exact-version evidence review.",
            details={"current_revision": instance.revision, "current_stage": source.code},
        )
    if transition.requires_submission and evidence is None:
        raise WorkflowRuleError(
            "conflict",
            "submission_file_required",
            "Submit this step from its deliverable, with a file that passed its malware scan.",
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
    bound = (
        None
        if evidence is None
        else evidence(
            connection,
            SubmissionStep(
                research_work_id=work.id,
                template_id=template.id,
                action=transition.code,
                from_stage=current.code,
                to_stage=target.code,
                revision=entry.revision,
                actor_user_id=principal.user_id,
                actor_role=actor_role,
                occurred_at=now,
            ),
        )
    )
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
        }
        | ({} if review_case_id is None else {"review_case_id": str(review_case_id)})
        | ({} if not escalated_review else {"escalation_resolution": True})
        | ({} if bound is None else {"submission_version_id": str(bound)}),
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
    return read_workflow(connection, principal, research_work_id, now=now), True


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
    evidence: SubmissionEvidence | None = None,
) -> tuple[Workflow, bool]:
    """Apply a transition using the workflow's ordinary stage authority."""
    return _perform_transition(
        connection,
        principal,
        research_work_id,
        action=action,
        workflow_revision=workflow_revision,
        comment=comment,
        idempotency_key=idempotency_key,
        now=now,
        evidence=evidence,
    )


def perform_submission_review_transition(
    connection: Connection,
    principal: Principal,
    review_case_id: UUID,
    research_work_id: UUID,
    *,
    action: str,
    workflow_revision: int,
    comment: str,
    idempotency_key: str,
    now: datetime,
) -> tuple[Workflow, bool]:
    """Apply an ordinary reviewer decision proven against one exact open case."""
    workflow = read_workflow(connection, principal, research_work_id, now=now, lock=True)
    current = workflow.current_stage
    from app.review_supervision.public import review_case_state

    if (
        workflow.instance.revision != workflow_revision
        or review_case_state(
            connection,
            review_case_id,
            research_work_id,
            workflow_revision,
            current.code,
        )
        != "OPEN"
    ):
        raise WorkflowRuleError(
            "conflict",
            "review_case_changed",
            "This review is no longer open at the current workflow stage.",
        )
    return _perform_transition(
        connection,
        principal,
        research_work_id,
        action=action,
        workflow_revision=workflow_revision,
        comment=comment,
        idempotency_key=idempotency_key,
        now=now,
        review_case_id=review_case_id,
    )


def resolve_escalated_review_transition(
    connection: Connection,
    principal: Principal,
    review_case_id: UUID,
    research_work_id: UUID,
    *,
    action: str,
    workflow_revision: int,
    comment: str,
    idempotency_key: str,
    now: datetime,
) -> tuple[Workflow, bool]:
    """Faculty-governance resolution for one verified, still-open escalated case."""
    workflow = read_workflow(connection, principal, research_work_id, now=now, lock=True)
    current = workflow.current_stage
    if (
        workflow.audience != "faculty_administrator"
        or principal.user_id == workflow.work.owner_user_id
        or workflow.instance.revision != workflow_revision
        or current.responsible not in {"supervisor", "examiner", "faculty_administrator"}
    ):
        raise WorkflowRuleError(
            "forbidden",
            "workflow_action_not_permitted",
            "Only an authorized faculty governor may resolve this escalation.",
        )
    # Local import avoids making the lifecycle module depend on review internals. The
    # review module's public contract proves this exact case, revision and stage.
    from app.review_supervision.public import is_open_escalation

    if not is_open_escalation(
        connection, review_case_id, research_work_id, workflow_revision, current.code
    ):
        raise WorkflowRuleError(
            "conflict",
            "review_escalation_changed",
            "This escalation is no longer open at the current workflow stage.",
        )
    return _perform_transition(
        connection,
        principal,
        research_work_id,
        action=action,
        workflow_revision=workflow_revision,
        comment=comment,
        idempotency_key=idempotency_key,
        now=now,
        review_case_id=review_case_id,
        escalated_review=True,
    )
