"""Read-only proposal access for other modules.

Other modules never query proposal tables. They ask this interface which proposal
revisions a person may reach, and read text only for revisions it has returned.
Every rule here comes from ``proposals.audience``; nothing widens it.

Related-work checks belong to a scope, and the scope fixes what they may compare:

- ``owner``: one researcher's proposals in one department. It compares with the
  current revision of each of the owner's other proposals there.
- ``department``: one department's submitted proposals, for its coordinators. It
  compares with the submitted revision of each other submitted proposal there.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import ColumnElement, Connection, Select, and_, exists, false, or_, select

from app.identity.public import Capability, Principal, display_names
from app.organization.public import faculty_departments, get_department
from app.research_lifecycle.access import ASSIGNED_CAPABILITY, assigned_positions, work_audience
from app.research_lifecycle.access import Audience as WorkAudience
from app.research_lifecycle.contracts import SubmissionEvidence
from app.research_lifecycle.filters import SemesterFilter as SemesterFilter
from app.research_lifecycle.proposals import (
    Audience,
    Proposal,
    audience,
    lock_proposal,
    proposals_by_id,
)
from app.research_lifecycle.research_works import (
    NEXT_STATUS,
    ImportedWork,
    Outcome,
    ResearchWork,
    apply_decision,
    get_research_work,
    import_research_work,
    research_work_for,
)
from app.research_lifecycle.tables import (
    proposal_versions,
    research_participants,
    research_proposals,
    research_works,
    work_assignments,
)
from app.research_lifecycle.team import load_team
from app.research_lifecycle.workflow_service import (
    WorkflowRuleError,
    perform_submission_review_transition,
    perform_transition,
    resolve_escalated_review_transition,
)
from app.research_lifecycle.workflows import history_of, instance_of, keyed_entry, load_template

ScopeKind = Literal["owner", "department"]


@dataclass(frozen=True, slots=True)
class CheckScope:
    kind: ScopeKind
    department_id: UUID
    owner_user_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class ProposalAccess:
    """How a principal reaches a proposal when working with related-work checks."""

    proposal_id: UUID
    scope: CheckScope
    # The revision this reader works from: the owner's current revision, or the
    # submitted revision for a coordinator.
    reference_version_id: UUID
    reference_version_number: int


@dataclass(frozen=True, slots=True)
class RevisionAccess:
    proposal: ProposalAccess
    version_id: UUID
    version_number: int


@dataclass(frozen=True, slots=True)
class RevisionText:
    version_id: UUID
    proposal_id: UUID
    version_number: int
    research_type: str
    department_id: UUID
    title: str
    abstract: str
    keywords: tuple[str, ...]
    methodology_summary: str
    saved_at: datetime


@dataclass(frozen=True, slots=True)
class RevisionReference:
    """What a reader may see about a revision they are allowed to open."""

    version_id: UUID
    proposal_id: UUID
    version_number: int
    title: str
    abstract: str
    research_type: str
    status: str
    saved_at: datetime
    submitted_at: datetime | None
    # The researcher's name for a coordinator; None when the reader is the researcher.
    researcher_name: str | None


def _scope(principal: Principal, proposal: Proposal) -> CheckScope | None:
    match audience(principal, proposal):
        case "owner":
            return CheckScope("owner", proposal.department_id, principal.user_id)
        case "coordinator":
            return CheckScope("department", proposal.department_id)
        case None:
            return None


def _version_numbers(connection: Connection, version_ids: Sequence[UUID]) -> dict[UUID, int]:
    if not version_ids:
        return {}
    rows = connection.execute(
        select(proposal_versions.c.id, proposal_versions.c.version_number).where(
            proposal_versions.c.id.in_(version_ids)
        )
    )
    return {version_id: number for version_id, number in rows}


def proposal_access(
    connection: Connection, principal: Principal, proposal_ids: Sequence[UUID]
) -> dict[UUID, ProposalAccess]:
    """Access to each proposal the principal may open; the others are left out."""
    visible: list[tuple[Proposal, CheckScope]] = []
    for proposal in proposals_by_id(connection, proposal_ids).values():
        scope = _scope(principal, proposal)
        if scope is not None:
            visible.append((proposal, scope))
    submitted = _version_numbers(
        connection,
        [
            proposal.submitted_version_id
            for proposal, scope in visible
            if scope.kind == "department" and proposal.submitted_version_id is not None
        ],
    )
    access: dict[UUID, ProposalAccess] = {}
    for proposal, scope in visible:
        if scope.kind == "owner":
            reference_id = proposal.current_version_id
            reference_number = proposal.current_version_number
        else:
            assert proposal.submitted_version_id is not None
            reference_id = proposal.submitted_version_id
            reference_number = submitted[reference_id]
        access[proposal.id] = ProposalAccess(proposal.id, scope, reference_id, reference_number)
    return access


def revision_access(
    connection: Connection, principal: Principal, version_id: UUID
) -> RevisionAccess | None:
    """The principal's access to one revision, or None when they may not open it."""
    row = connection.execute(
        select(proposal_versions.c.proposal_id, proposal_versions.c.version_number).where(
            proposal_versions.c.id == version_id
        )
    ).first()
    if row is None:
        return None
    proposal_id, version_number = row
    access = proposal_access(connection, principal, [proposal_id]).get(proposal_id)
    if access is None:
        return None
    if access.scope.kind == "department" and version_id != access.reference_version_id:
        return None
    return RevisionAccess(access, version_id, version_number)


def comparison_corpus(
    connection: Connection, scope: CheckScope, *, exclude_proposal_id: UUID
) -> list[UUID]:
    """The revisions a check in this scope compares with: exactly what the scope can open."""
    if scope.kind == "owner":
        column = research_proposals.c.current_version_id
        conditions = (
            research_proposals.c.owner_user_id == scope.owner_user_id,
            research_proposals.c.department_id == scope.department_id,
        )
    else:
        column = research_proposals.c.submitted_version_id
        conditions = (
            research_proposals.c.department_id == scope.department_id,
            research_proposals.c.status == "submitted",
        )
    rows = connection.execute(
        select(column)
        .where(*conditions, research_proposals.c.id != exclude_proposal_id)
        .order_by(research_proposals.c.id)
    ).scalars()
    return [version_id for version_id in rows if version_id is not None]


def revision_texts(connection: Connection, version_ids: Sequence[UUID]) -> dict[UUID, RevisionText]:
    """Text of revisions the caller has already established access to."""
    if not version_ids:
        return {}
    rows = connection.execute(
        select(
            proposal_versions,
            research_proposals.c.research_type,
            research_proposals.c.department_id,
        )
        .join(research_proposals, research_proposals.c.id == proposal_versions.c.proposal_id)
        .where(proposal_versions.c.id.in_(version_ids))
    ).mappings()
    return {
        row["id"]: RevisionText(
            version_id=row["id"],
            proposal_id=row["proposal_id"],
            version_number=row["version_number"],
            research_type=row["research_type"],
            department_id=row["department_id"],
            title=row["title"],
            abstract=row["abstract"],
            keywords=tuple(row["keywords"]),
            methodology_summary=row["methodology_summary"],
            saved_at=row["created_at"],
        )
        for row in rows
    }


def revision_references(
    connection: Connection, principal: Principal, version_ids: Sequence[UUID]
) -> dict[UUID, RevisionReference]:
    """References for the revisions the principal may open; the others are left out."""
    texts = revision_texts(connection, version_ids)
    proposals = proposals_by_id(connection, list({text.proposal_id for text in texts.values()}))
    visible: list[tuple[RevisionText, Proposal, bool]] = []
    for text in texts.values():
        proposal = proposals[text.proposal_id]
        match audience(principal, proposal):
            case "owner":
                visible.append((text, proposal, True))
            case "coordinator" if text.version_id == proposal.submitted_version_id:
                visible.append((text, proposal, False))
            case _:
                pass
    names = display_names(
        connection, list({proposal.owner_user_id for _, proposal, own in visible if not own})
    )
    return {
        text.version_id: RevisionReference(
            version_id=text.version_id,
            proposal_id=text.proposal_id,
            version_number=text.version_number,
            title=text.title,
            abstract=text.abstract,
            research_type=text.research_type,
            status=proposal.status,
            saved_at=text.saved_at,
            submitted_at=proposal.submitted_at,
            researcher_name=None if own else names.get(proposal.owner_user_id),
        )
        for text, proposal, own in visible
    }


@dataclass(frozen=True, slots=True)
class DecisionTarget:
    """A proposal revision a principal is asking to decide, with its proposal locked."""

    proposal_id: UUID
    version_id: UUID
    version_number: int
    audience: Audience
    status: str
    submitted_version_id: UUID | None
    owner_user_id: UUID
    department_id: UUID
    research_type: str


def decision_target(
    connection: Connection, principal: Principal, version_id: UUID
) -> DecisionTarget | None:
    """Lock the revision's proposal for a decision; None when it is concealed from the caller.

    Coordinators reach only the latest submitted revision, exactly as they read it.
    """
    row = connection.execute(
        select(proposal_versions.c.proposal_id, proposal_versions.c.version_number).where(
            proposal_versions.c.id == version_id
        )
    ).first()
    if row is None:
        return None
    proposal_id, version_number = row
    proposal = lock_proposal(connection, proposal_id)
    if proposal is None:
        return None
    reader = audience(principal, proposal)
    if reader is None or (reader == "coordinator" and version_id != proposal.submitted_version_id):
        return None
    return DecisionTarget(
        proposal_id=proposal.id,
        version_id=version_id,
        version_number=version_number,
        audience=reader,
        status=proposal.status,
        submitted_version_id=proposal.submitted_version_id,
        owner_user_id=proposal.owner_user_id,
        department_id=proposal.department_id,
        research_type=proposal.research_type,
    )


def apply_proposal_decision(
    connection: Connection,
    target: DecisionTarget,
    *,
    outcome: Outcome,
    decision_id: UUID,
    actor: Principal,
    policy_version: str,
    now: datetime,
) -> ResearchWork | None:
    """Apply a recorded decision to the submitted revision it was made on.

    The caller obtained ``target`` from ``decision_target`` in the same transaction, so
    the proposal is still locked, and has checked the actor's authority.
    """
    proposal = lock_proposal(connection, target.proposal_id)
    assert proposal is not None and proposal.submitted_version_id == target.version_id
    return apply_decision(
        connection,
        proposal,
        outcome=outcome,
        decision_id=decision_id,
        actor=actor,
        policy_version=policy_version,
        now=now,
    )


def proposal_audience(
    connection: Connection, principal: Principal, proposal_id: UUID
) -> Audience | None:
    """How the principal may read a proposal, or None when it is concealed."""
    proposal = proposals_by_id(connection, [proposal_id]).get(proposal_id)
    return None if proposal is None else audience(principal, proposal)


def research_work_of(connection: Connection, proposal_id: UUID) -> ResearchWork | None:
    """The ResearchWork an approved proposal became, if any."""
    return research_work_for(connection, proposal_id)


@dataclass(frozen=True, slots=True)
class WorkAccess:
    """How a person may see a ResearchWork, from the rules in ``access``."""

    research_work_id: UUID
    owner_user_id: UUID
    department_id: UUID
    faculty_id: UUID
    research_type: str
    status: str
    audience: WorkAudience
    # The title the work was registered with, from its approved proposal.
    title: str = ""
    # The person is the lead researcher or an active co-researcher, whatever role they
    # are acting in now (RM-033: staff validate their own work only as researchers).
    participates: bool = False
    # The team positions ("supervisor", "examiner") the person holds and acts in now.
    positions: frozenset[str] = frozenset()
    # Whether the work has a supervisor who still holds the Supervisor role (RM-101).
    has_supervisor: bool = False

    @property
    def as_participant(self) -> bool:
        """Whether they act as the lead researcher or a co-researcher, in a researcher role."""
        return self.audience in ("owner", "co_researcher")


@dataclass(frozen=True, slots=True)
class WorkScope:
    research_work_id: UUID
    owner_user_id: UUID
    department_id: UUID
    faculty_id: UUID
    research_type: str
    status: str
    title: str


@dataclass(frozen=True, slots=True)
class GraphParticipationSource:
    """One active, authoritative participation projected by RM-051."""

    participation_id: UUID
    user_id: UUID
    contribution_role: str


@dataclass(frozen=True, slots=True)
class GraphAssignmentSource:
    """One active, authoritative work-level assignment projected by RM-051."""

    assignment_id: UUID
    user_id: UUID
    role: str


@dataclass(frozen=True, slots=True)
class GraphWorkSource:
    """Provider-neutral verified facts exposed to the graph projection module."""

    work: WorkScope
    participations: tuple[GraphParticipationSource, ...]
    assignments: tuple[GraphAssignmentSource, ...]


@dataclass(frozen=True, slots=True)
class ReviewContext:
    """Workflow and authority provenance for a submitted review stage."""

    research_work_id: UUID
    title: str
    research_type: str
    owner_user_id: UUID
    department_id: UUID
    faculty_id: UUID
    workflow_instance_id: UUID
    workflow_revision: int
    stage: str
    responsible: str
    current_revision: int
    current_stage: str
    assignment_id: UUID | None
    assigned_user_id: UUID | None
    # RM-105: the work's semester, for the review queue's filter.
    semester_id: UUID | None = None


def review_context_at_revision(
    connection: Connection, research_work_id: UUID, workflow_revision: int, *, now: datetime
) -> ReviewContext | None:
    """Describe the stage entered by one workflow revision for RM-041 case creation."""
    work = get_research_work(connection, research_work_id)
    instance = instance_of(connection, research_work_id)
    if work is None or instance is None:
        return None
    template = load_template(connection, instance.template_id)
    entry = next(
        (
            item
            for item in history_of(connection, instance.id)
            if item.revision == workflow_revision
        ),
        None,
    )
    if entry is None:
        return None
    stage = template.stage(entry.to_stage_id)
    if stage.responsible not in {"supervisor", "examiner", "faculty_administrator"}:
        return None
    department = get_department(connection, work.department_id)
    assert department is not None
    team = load_team(connection, work.id, work.department_id, now=now)
    assignment = (
        team.eligible_assignment(stage.responsible)
        if stage.responsible in {"supervisor", "examiner"}
        else None
    )
    return ReviewContext(
        research_work_id=work.id,
        title=work.title,
        research_type=work.research_type,
        semester_id=work.semester_id,
        owner_user_id=work.owner_user_id,
        department_id=work.department_id,
        faculty_id=department.faculty_id,
        workflow_instance_id=instance.id,
        workflow_revision=entry.revision,
        stage=stage.code,
        responsible=stage.responsible,
        current_revision=instance.revision,
        current_stage=template.stage(instance.current_stage_id).code,
        assignment_id=None if assignment is None else assignment.id,
        assigned_user_id=None if assignment is None else assignment.user_id,
    )


def work_scope(connection: Connection, research_work_id: UUID) -> WorkScope | None:
    """Organizational and research-type identity for another module's owned record."""
    work = get_research_work(connection, research_work_id)
    if work is None:
        return None
    department = get_department(connection, work.department_id)
    assert department is not None
    return WorkScope(
        research_work_id=work.id,
        owner_user_id=work.owner_user_id,
        department_id=work.department_id,
        faculty_id=department.faculty_id,
        research_type=work.research_type,
        status=work.status,
        title=work.title,
    )


def graph_work_source(connection: Connection, research_work_id: UUID) -> GraphWorkSource | None:
    """Return current verified relationship facts without exposing module-owned tables."""
    scope = work_scope(connection, research_work_id)
    if scope is None:
        return None
    participation_rows = connection.execute(
        select(
            research_participants.c.id,
            research_participants.c.user_id,
            research_participants.c.contribution_role,
        )
        .where(
            research_participants.c.research_work_id == research_work_id,
            research_participants.c.ended_at.is_(None),
        )
        .order_by(research_participants.c.contribution_role, research_participants.c.user_id)
    )
    assignment_rows = connection.execute(
        select(work_assignments.c.id, work_assignments.c.user_id, work_assignments.c.role)
        .where(
            work_assignments.c.research_work_id == research_work_id,
            work_assignments.c.ended_at.is_(None),
        )
        .order_by(work_assignments.c.role, work_assignments.c.user_id)
    )
    return GraphWorkSource(
        work=scope,
        participations=tuple(
            GraphParticipationSource(row.id, row.user_id, row.contribution_role)
            for row in participation_rows
        ),
        assignments=tuple(
            GraphAssignmentSource(row.id, row.user_id, row.role) for row in assignment_rows
        ),
    )


def graph_work_ids(connection: Connection) -> tuple[UUID, ...]:
    """Stable ordering for reconciliation and deterministic full rebuilds."""
    rows = connection.execute(select(research_works.c.id).order_by(research_works.c.id))
    return tuple(rows.scalars())


def work_access(
    connection: Connection, principal: Principal, research_work_id: UUID, *, now: datetime
) -> WorkAccess | None:
    """The principal's access to a ResearchWork, or None when it must stay invisible."""
    work = get_research_work(connection, research_work_id)
    if work is None:
        return None
    department = get_department(connection, work.department_id)
    assert department is not None
    team = load_team(connection, work.id, work.department_id, now=now)
    seen_as = work_audience(principal, work, department.faculty_id, team)
    if seen_as is None:
        return None
    return WorkAccess(
        research_work_id=work.id,
        owner_user_id=work.owner_user_id,
        department_id=work.department_id,
        faculty_id=department.faculty_id,
        research_type=work.research_type,
        status=work.status,
        audience=seen_as,
        title=work.title,
        participates=work.owner_user_id == principal.user_id
        or team.participation_of(principal.user_id) is not None,
        positions=assigned_positions(principal, work, team),
        has_supervisor=team.eligible_assignment("supervisor") is not None,
    )


def visible_work_condition(principal: Principal) -> ColumnElement[bool]:
    """SQL predicate for every ResearchWork visible to the active role.

    Search, counts and facets use this predicate before reading any derived text.
    It mirrors ``work_audience`` without loading concealed works into application memory.
    """
    role = principal.active_role
    if role is None:
        return false()
    in_department = research_works.c.department_id == role.scope.department_id
    if principal.can(Capability.WORKSPACE_RESEARCH):
        participates = exists(
            select(research_participants.c.id).where(
                research_participants.c.research_work_id == research_works.c.id,
                research_participants.c.user_id == principal.user_id,
                research_participants.c.ended_at.is_(None),
            )
        )
        return and_(
            in_department,
            or_(research_works.c.owner_user_id == principal.user_id, participates),
        )
    # Every position the active role can act in; a supervisor also examines (RM-100).
    positions = [
        position
        for position, capability in ASSIGNED_CAPABILITY.items()
        if principal.can(capability)
    ]
    if positions:
        assigned = exists(
            select(work_assignments.c.id).where(
                work_assignments.c.research_work_id == research_works.c.id,
                work_assignments.c.user_id == principal.user_id,
                work_assignments.c.role.in_(positions),
                work_assignments.c.ended_at.is_(None),
            )
        )
        return and_(in_department, assigned)
    if principal.can(Capability.WORKSPACE_DEPARTMENT):
        return in_department
    if principal.can(Capability.WORKSPACE_FACULTY) and role.scope.faculty_id is not None:
        return research_works.c.department_id.in_(faculty_departments(role.scope.faculty_id))
    if principal.can(Capability.WORKSPACE_RESEARCH_ADMINISTRATION):
        return research_works.c.status.in_(("completed", "archived"))
    return false()


def visible_work_search_query(
    principal: Principal,
) -> Select[UUID, str, str, UUID]:
    """Authorized work metadata for derived search modules to join before retrieval."""
    return select(
        research_works.c.id.label("research_work_id"),
        research_works.c.research_type,
        research_works.c.status.label("work_status"),
        research_works.c.department_id,
    ).where(visible_work_condition(principal))


def visible_work_coverage_query(
    principal: Principal,
) -> Select[UUID, str, str, UUID, str, datetime, UUID | None]:
    """Authorized authoritative fields used by coverage aggregation.

    The visibility predicate stays owned by Research Lifecycle. Analytics receives
    only rows the active role may see and never reconstructs authorization itself.
    """
    return select(
        research_works.c.id.label("research_work_id"),
        research_works.c.research_type,
        research_works.c.status.label("work_status"),
        research_works.c.department_id,
        research_works.c.title,
        research_works.c.created_at,
        research_works.c.semester_id,
    ).where(visible_work_condition(principal))


def works_in_semester(semester: SemesterFilter) -> Select[tuple[UUID]]:
    """RM-105: ids of works in a semester, or with none, for other modules' filters."""
    condition = (
        research_works.c.semester_id.is_(None)
        if semester == "none"
        else research_works.c.semester_id == semester
    )
    return select(research_works.c.id).where(condition)


# RM-061 (approved decision D1): a researcher may send a collaboration or continuation
# request about another person's work in their own department, and sees only a minimal
# card of it. Active work takes contribution requests; completed or archived work takes
# continuation requests. Nothing here widens search, discovery, graph, coverage or the
# ResearchWork page.
REQUEST_KIND_FOR_STATUS: dict[str, str] = {
    "active": "CONTRIBUTION",
    "completed": "CONTINUATION",
    "archived": "CONTINUATION",
}


@dataclass(frozen=True, slots=True)
class RequestableWork:
    """The minimal card of a work the principal may send a request about."""

    research_work_id: UUID
    owner_user_id: UUID
    department_id: UUID
    research_type: str
    status: str
    title: str
    created_at: datetime


def requestable_work_query(
    principal: Principal,
) -> Select[UUID, UUID, UUID, str, str, str, datetime]:
    """Works the principal may send a request about, with only the card's columns.

    The principal acts as a researcher in the work's department and is neither its lead
    researcher nor an active co-researcher.
    """
    query = select(
        research_works.c.id.label("research_work_id"),
        research_works.c.owner_user_id,
        research_works.c.department_id,
        research_works.c.research_type,
        research_works.c.status,
        research_works.c.title,
        research_works.c.created_at,
    )
    role = principal.active_role
    if (
        role is None
        or role.scope.department_id is None
        or not principal.can(Capability.WORKSPACE_RESEARCH)
    ):
        return query.where(false())
    participates = exists(
        select(research_participants.c.id).where(
            research_participants.c.research_work_id == research_works.c.id,
            research_participants.c.user_id == principal.user_id,
            research_participants.c.ended_at.is_(None),
        )
    )
    return query.where(
        research_works.c.department_id == role.scope.department_id,
        research_works.c.owner_user_id != principal.user_id,
        ~participates,
    )


def requestable_work(
    connection: Connection, principal: Principal, research_work_id: UUID
) -> RequestableWork | None:
    """The work's card when the principal may send a request about it."""
    row = (
        connection.execute(
            requestable_work_query(principal).where(research_works.c.id == research_work_id)
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    return RequestableWork(
        research_work_id=row["research_work_id"],
        owner_user_id=row["owner_user_id"],
        department_id=row["department_id"],
        research_type=row["research_type"],
        status=row["status"],
        title=row["title"],
        created_at=row["created_at"],
    )


@dataclass(frozen=True, slots=True)
class ProgressStep:
    """One recorded workflow step: the start has no action and no source stage."""

    action: str | None
    from_stage: str | None
    to_stage: str
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class WorkflowProgress:
    template_id: UUID
    current_stage: str
    # Stage code to its name, in template order.
    stage_names: dict[str, str]
    # Oldest first.
    steps: tuple[ProgressStep, ...]


def workflow_progress(connection: Connection, research_work_id: UUID) -> WorkflowProgress | None:
    """Where a ResearchWork's workflow stands and how it got there; no authorization."""
    instance = instance_of(connection, research_work_id)
    if instance is None:
        return None
    template = load_template(connection, instance.template_id)
    codes = {stage.id: stage.code for stage in template.stages}
    return WorkflowProgress(
        template_id=template.id,
        current_stage=codes[instance.current_stage_id],
        stage_names={stage.code: stage.name for stage in template.stages},
        steps=tuple(
            ProgressStep(
                action=None
                if entry.transition_id is None
                else template.transition_by_id(entry.transition_id).code,
                from_stage=None if entry.from_stage_id is None else codes[entry.from_stage_id],
                to_stage=codes[entry.to_stage_id],
                occurred_at=entry.occurred_at,
            )
            for entry in history_of(connection, instance.id)
        ),
    )


@dataclass(frozen=True, slots=True)
class SubmittedStep:
    # The workflow revision the submission step created.
    revision: int
    # False when an idempotent retry returned the step recorded earlier.
    created: bool


def submit_workflow_step(
    connection: Connection,
    principal: Principal,
    research_work_id: UUID,
    *,
    action: str,
    workflow_revision: int,
    comment: str | None,
    idempotency_key: str,
    now: datetime,
    evidence: SubmissionEvidence,
) -> SubmittedStep:
    """Perform a submission transition with its evidence binder (RM-031).

    The workflow's own rules apply unchanged, in their order; a refusal raises
    ``WorkflowRuleError`` and writes nothing.
    """
    workflow, created = perform_transition(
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
    if created:
        return SubmittedStep(revision=workflow.instance.revision, created=True)
    keyed = keyed_entry(connection, principal.user_id, idempotency_key)
    assert keyed is not None
    return SubmittedStep(revision=keyed[1].revision, created=False)


def resolve_escalated_review_step(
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
) -> int:
    """Resolve one case whose escalation is verified through review's public contract."""
    workflow, _created = resolve_escalated_review_transition(
        connection,
        principal,
        review_case_id,
        research_work_id,
        action=action,
        workflow_revision=workflow_revision,
        comment=comment,
        idempotency_key=idempotency_key,
        now=now,
    )
    return workflow.instance.revision


def perform_submission_review_step(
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
) -> int:
    """Perform one decision from an exact, still-open submission review case."""
    workflow, _created = perform_submission_review_transition(
        connection,
        principal,
        review_case_id,
        research_work_id,
        action=action,
        workflow_revision=workflow_revision,
        comment=comment,
        idempotency_key=idempotency_key,
        now=now,
    )
    return workflow.instance.revision


from app.research_lifecycle.filters import (  # noqa: E402
    SemesterFilter,
    filter_conditions,
    parse_research_type,
    parse_semester,
)

__all__ = [
    "works_in_semester",
    "SemesterFilter",
    "filter_conditions",
    "parse_research_type",
    "parse_semester",
    "NEXT_STATUS",
    "ImportedWork",
    "WorkTitle",
    "import_research_work",
    "department_work_titles",
    "PublicationAuthorCandidate",
    "publication_author_candidates",
    "SubmittedStep",
    "WorkflowRuleError",
    "submit_workflow_step",
    "ProgressStep",
    "WorkAccess",
    "WorkScope",
    "GraphAssignmentSource",
    "GraphParticipationSource",
    "GraphWorkSource",
    "WorkAudience",
    "WorkflowProgress",
    "work_access",
    "work_scope",
    "graph_work_ids",
    "graph_work_source",
    "visible_work_condition",
    "visible_work_search_query",
    "workflow_progress",
    "Audience",
    "CheckScope",
    "DecisionTarget",
    "Outcome",
    "ResearchWork",
    "ReviewContext",
    "apply_proposal_decision",
    "decision_target",
    "proposal_audience",
    "research_work_of",
    "review_context_at_revision",
    "perform_submission_review_step",
    "resolve_escalated_review_step",
    "ProposalAccess",
    "RevisionAccess",
    "RevisionReference",
    "RevisionText",
    "ScopeKind",
    "comparison_corpus",
    "proposal_access",
    "revision_access",
    "revision_references",
    "revision_texts",
]


@dataclass(frozen=True, slots=True)
class PublicationAuthorCandidate:
    """An active participant who may be named as a public author (RM-071)."""

    user_id: UUID
    display_name: str
    contribution_role: str


def publication_author_candidates(
    connection: Connection, research_work_id: UUID
) -> tuple[PublicationAuthorCandidate, ...]:
    """The lead, then active co-researchers in joining order. Supervisors and examiners
    are not authors of the work, so they are never candidates."""
    rows = connection.execute(
        select(
            research_participants.c.user_id,
            research_participants.c.contribution_role,
        )
        .where(
            research_participants.c.research_work_id == research_work_id,
            research_participants.c.ended_at.is_(None),
        )
        .order_by(
            (research_participants.c.contribution_role != "lead"),
            research_participants.c.started_at,
            research_participants.c.user_id,
        )
    ).all()
    names = display_names(connection, [row.user_id for row in rows])
    return tuple(
        PublicationAuthorCandidate(row.user_id, names.get(row.user_id, ""), row.contribution_role)
        for row in rows
    )


@dataclass(frozen=True, slots=True)
class WorkTitle:
    """A department's work, by title, for import duplicate checks (RM-082)."""

    research_work_id: UUID
    title: str
    origin: str
    import_reference: str | None


def department_work_titles(connection: Connection, department_id: UUID) -> tuple[WorkTitle, ...]:
    """Every work's title in one department. Callers are import administrators, who
    already see the department's records; titles only, no research content."""
    rows = connection.execute(
        select(
            research_works.c.id,
            research_works.c.title,
            research_works.c.origin,
            research_works.c.import_reference,
        )
        .where(research_works.c.department_id == department_id)
        .order_by(research_works.c.id)
    )
    return tuple(WorkTitle(row.id, row.title, row.origin, row.import_reference) for row in rows)
