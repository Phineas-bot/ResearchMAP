"""Proposals: a mutable head backed by immutable, ordered revisions.

Visibility is least-privilege and decided here, at query time:

- The owner reads and edits a proposal while acting in an active role with
  ``workspace.research`` whose scope covers the proposal's department.
- Once submitted, a proposal is also readable by active Department Coordinators
  (``workspace.department``) for exactly its department, who see only the latest
  submitted revision, in every later state. Drafts never reach them, not even in counts.
- After a revision request the owner edits again and resubmits; until then their new
  revisions stay private and coordinators keep the previously submitted one.

Every other caller sees the same outcome as a missing proposal, so drafts cannot
be discovered.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, func, select, update

from app.governance_audit.public import record_audit
from app.identity.public import Capability, Principal
from app.organization.public import get_department
from app.research_lifecycle.events import proposal_submitted
from app.research_lifecycle.filters import SemesterFilter, filter_conditions
from app.research_lifecycle.tables import proposal_versions, research_proposals
from app.system.observability import current_correlation_id
from app.system.work import append_outbox_event

ResearchType = Literal["BSC_PROJECT", "MASTERS_THESIS", "FACULTY_RESEARCH"]
RESEARCH_TYPES: frozenset[str] = frozenset(("BSC_PROJECT", "MASTERS_THESIS", "FACULTY_RESEARCH"))
Audience = Literal["owner", "coordinator"]
ProposalStatus = Literal["draft", "submitted", "revision_requested", "approved", "rejected"]
# The owner may save revisions and submit only in these states.
EDITABLE_STATUSES: frozenset[str] = frozenset(("draft", "revision_requested"))
FINAL_STATUSES: frozenset[str] = frozenset(("approved", "rejected"))


class ProposalRuleError(Exception):
    def __init__(
        self,
        kind: Literal["not_found", "conflict", "invalid"],
        code: str,
        message: str,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.code = code
        self.message = message
        self.details = dict(details or {})


def _not_found() -> ProposalRuleError:
    return ProposalRuleError("not_found", "not_found", "Resource not found.")


@dataclass(frozen=True, slots=True)
class RevisionContent:
    title: str
    abstract: str
    keywords: tuple[str, ...]
    methodology_summary: str


@dataclass(frozen=True, slots=True)
class ProposalVersion:
    id: UUID
    proposal_id: UUID
    version_number: int
    content: RevisionContent
    created_by: UUID
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Proposal:
    id: UUID
    owner_user_id: UUID
    department_id: UUID
    research_type: str
    status: str
    title: str
    current_version_id: UUID
    current_version_number: int
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None
    submitted_version_id: UUID | None
    submitted_by: UUID | None
    decided_at: datetime | None
    semester_id: UUID | None = None


def _proposal(row: RowMapping) -> Proposal:
    return Proposal(
        id=row["id"],
        owner_user_id=row["owner_user_id"],
        department_id=row["department_id"],
        research_type=row["research_type"],
        status=row["status"],
        title=row["title"],
        current_version_id=row["current_version_id"],
        current_version_number=row["current_version_number"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        submitted_at=row["submitted_at"],
        submitted_version_id=row["submitted_version_id"],
        submitted_by=row["submitted_by"],
        decided_at=row["decided_at"],
        semester_id=row["semester_id"],
    )


def _version(row: RowMapping) -> ProposalVersion:
    return ProposalVersion(
        id=row["id"],
        proposal_id=row["proposal_id"],
        version_number=row["version_number"],
        content=RevisionContent(
            title=row["title"],
            abstract=row["abstract"],
            keywords=tuple(row["keywords"]),
            methodology_summary=row["methodology_summary"],
        ),
        created_by=row["created_by"],
        created_at=row["created_at"],
    )


def drafting_department(principal: Principal) -> UUID | None:
    """The department whose proposals the principal may draft in their active role."""
    role = principal.active_role
    if role is None or not principal.can(Capability.WORKSPACE_RESEARCH):
        return None
    return role.scope.department_id


def reviewing_department(principal: Principal) -> UUID | None:
    """The department whose submitted proposals the principal coordinates, if any."""
    role = principal.active_role
    if role is None or not principal.can(Capability.WORKSPACE_DEPARTMENT):
        return None
    return role.scope.department_id


def audience(principal: Principal, proposal: Proposal) -> Audience | None:
    """How the principal may see the proposal, or None when it must stay invisible."""
    if (
        proposal.owner_user_id == principal.user_id
        and drafting_department(principal) == proposal.department_id
    ):
        return "owner"
    if proposal.status != "draft" and reviewing_department(principal) == proposal.department_id:
        return "coordinator"
    return None


def _insert_version(
    connection: Connection,
    *,
    proposal_id: UUID,
    number: int,
    content: RevisionContent,
    author: UUID,
    now: datetime,
) -> UUID:
    version_id = uuid4()
    connection.execute(
        proposal_versions.insert().values(
            id=version_id,
            proposal_id=proposal_id,
            version_number=number,
            title=content.title,
            abstract=content.abstract,
            keywords=list(content.keywords),
            methodology_summary=content.methodology_summary,
            created_by=author,
            created_at=now,
        )
    )
    return version_id


def _audit(
    connection: Connection,
    principal: Principal,
    *,
    action: str,
    proposal_id: UUID,
    now: datetime,
    details: Mapping[str, Any],
) -> None:
    record_audit(
        connection,
        action=action,
        resource_type="research_proposal",
        resource_id=proposal_id,
        actor_user_id=principal.user_id,
        actor_role=None if principal.active_role is None else principal.active_role.role_code,
        occurred_at=now,
        details=details,
    )


def create_proposal(
    connection: Connection,
    principal: Principal,
    *,
    research_type: ResearchType,
    content: RevisionContent,
    now: datetime,
    semester_id: UUID | None = None,
) -> UUID:
    department_id = drafting_department(principal)
    assert department_id is not None, "callers must require workspace.research first"
    proposal_id = uuid4()
    connection.execute(
        research_proposals.insert().values(
            id=proposal_id,
            owner_user_id=principal.user_id,
            department_id=department_id,
            research_type=research_type,
            status="draft",
            title=content.title,
            current_version_id=None,
            current_version_number=1,
            created_at=now,
            updated_at=now,
            semester_id=semester_id,
        )
    )
    version_id = _insert_version(
        connection,
        proposal_id=proposal_id,
        number=1,
        content=content,
        author=principal.user_id,
        now=now,
    )
    connection.execute(
        update(research_proposals)
        .where(research_proposals.c.id == proposal_id)
        .values(current_version_id=version_id)
    )
    _audit(
        connection,
        principal,
        action="proposal.created",
        proposal_id=proposal_id,
        now=now,
        details={
            "version_number": 1,
            "semester_id": None if semester_id is None else str(semester_id),
        },
    )
    return proposal_id


def change_semester(
    connection: Connection,
    principal: Principal,
    proposal_id: UUID,
    *,
    semester_id: UUID,
    now: datetime,
) -> None:
    """RM-105: the owner moves an editable proposal to another semester (audited)."""
    proposal = get_proposal(connection, principal, proposal_id, for_update=True)
    if audience(principal, proposal) != "owner":
        raise _not_found()
    if proposal.status not in EDITABLE_STATUSES:
        raise ProposalRuleError(
            "conflict",
            "proposal_not_editable",
            "The semester can change only while the proposal is a draft or returned for revision.",
        )
    if proposal.semester_id == semester_id:
        return
    connection.execute(
        update(research_proposals)
        .where(research_proposals.c.id == proposal_id)
        .values(semester_id=semester_id, updated_at=now)
    )
    _audit(
        connection,
        principal,
        action="proposal.semester_changed",
        proposal_id=proposal_id,
        now=now,
        details={
            "from": None if proposal.semester_id is None else str(proposal.semester_id),
            "to": str(semester_id),
        },
    )


def get_proposal(
    connection: Connection, principal: Principal, proposal_id: UUID, *, for_update: bool = False
) -> Proposal:
    statement = select(research_proposals).where(research_proposals.c.id == proposal_id)
    if for_update:
        statement = statement.with_for_update()
    row = connection.execute(statement).mappings().first()
    if row is None:
        raise _not_found()
    proposal = _proposal(row)
    if audience(principal, proposal) is None:
        raise _not_found()
    return proposal


def _not_editable(proposal: Proposal) -> ProposalRuleError:
    if proposal.status in FINAL_STATUSES:
        return ProposalRuleError(
            "conflict", "proposal_decided", "This proposal has a final decision."
        )
    return ProposalRuleError(
        "conflict", "proposal_already_submitted", "This proposal was already submitted."
    )


def _owned_editable(
    connection: Connection, principal: Principal, proposal_id: UUID, *, base_version_number: int
) -> Proposal:
    """Lock a proposal the principal owns and check it is the one they are working on."""
    proposal = get_proposal(connection, principal, proposal_id, for_update=True)
    if audience(principal, proposal) != "owner":
        raise _not_found()
    if proposal.status not in EDITABLE_STATUSES:
        raise _not_editable(proposal)
    if base_version_number != proposal.current_version_number:
        raise ProposalRuleError(
            "conflict",
            "stale_revision",
            "A newer revision was saved. Reload the proposal before saving.",
        )
    return proposal


def save_revision(
    connection: Connection,
    principal: Principal,
    proposal_id: UUID,
    *,
    base_version_number: int,
    content: RevisionContent,
    now: datetime,
) -> int:
    """Append the next immutable revision if the caller edited the current one."""
    proposal = get_proposal(connection, principal, proposal_id, for_update=True)
    if audience(principal, proposal) != "owner":
        raise _not_found()
    if proposal.status not in EDITABLE_STATUSES:
        raise ProposalRuleError(
            "conflict",
            "proposal_not_editable",
            "Only drafts and proposals returned for revision can be revised.",
        )
    if base_version_number != proposal.current_version_number:
        raise ProposalRuleError(
            "conflict",
            "stale_revision",
            "A newer revision was saved. Reload the proposal before saving.",
        )
    current = get_version_by_id(connection, principal, proposal.current_version_id)
    if current.content == content:
        raise ProposalRuleError(
            "conflict", "revision_unchanged", "The revision has no changes to save."
        )
    number = proposal.current_version_number + 1
    version_id = _insert_version(
        connection,
        proposal_id=proposal_id,
        number=number,
        content=content,
        author=principal.user_id,
        now=now,
    )
    connection.execute(
        update(research_proposals)
        .where(research_proposals.c.id == proposal_id)
        .values(
            title=content.title,
            current_version_id=version_id,
            current_version_number=number,
            updated_at=now,
        )
    )
    _audit(
        connection,
        principal,
        action="proposal.revision_saved",
        proposal_id=proposal_id,
        now=now,
        details={"version_number": number},
    )
    return number


def submission_problems(research_type: str, content: RevisionContent) -> list[dict[str, str]]:
    """Field errors that stop a revision from being submitted; empty when it is complete."""
    problems: list[dict[str, str]] = []
    if research_type not in RESEARCH_TYPES:
        problems.append({"field": "research_type", "message": "Choose a research type."})
    if not content.title.strip():
        problems.append({"field": "title", "message": "Add a title before submitting."})
    if not content.abstract.strip():
        problems.append({"field": "abstract", "message": "Add an abstract before submitting."})
    if not any(keyword.strip() for keyword in content.keywords):
        problems.append(
            {"field": "keywords", "message": "Add at least one keyword before submitting."}
        )
    if not content.methodology_summary.strip():
        problems.append(
            {
                "field": "methodology_summary",
                "message": "Add a methodology summary before submitting.",
            }
        )
    return problems


def _correlation_id() -> UUID:
    current = current_correlation_id()
    return UUID(current) if current is not None else uuid4()


def submit_proposal(
    connection: Connection,
    principal: Principal,
    proposal_id: UUID,
    *,
    base_version_number: int,
    now: datetime,
) -> None:
    """Submit the exact current revision of a complete draft, or resubmit after a
    revision request with a revision saved since the reviewed one.

    The status, the submission fields, the audit record and the outbox event are
    written in the caller's transaction, so a failure leaves no trace of any of them.
    The row lock makes concurrent submissions of one proposal serial.
    """
    proposal = _owned_editable(
        connection, principal, proposal_id, base_version_number=base_version_number
    )
    if (
        proposal.status == "revision_requested"
        and proposal.current_version_id == proposal.submitted_version_id
    ):
        # A reviewed revision has its outcome; only a later one can be reviewed again.
        raise ProposalRuleError(
            "conflict",
            "resubmission_needs_new_revision",
            "Save a revision with your changes before resubmitting.",
        )
    current = get_version_by_id(connection, principal, proposal.current_version_id)
    problems = submission_problems(proposal.research_type, current.content)
    if problems:
        raise ProposalRuleError(
            "invalid",
            "proposal_incomplete",
            "Complete the proposal before submitting it.",
            details={"field_errors": problems},
        )
    department = get_department(connection, proposal.department_id)
    if department is None or department.status != "active":
        raise ProposalRuleError(
            "conflict",
            "department_unavailable",
            "The proposal's department is not accepting submissions.",
        )
    connection.execute(
        update(research_proposals)
        .where(research_proposals.c.id == proposal.id)
        .values(
            status="submitted",
            submitted_at=now,
            submitted_by=principal.user_id,
            submitted_version_id=current.id,
            updated_at=now,
        )
    )
    _audit(
        connection,
        principal,
        action="proposal.submitted",
        proposal_id=proposal.id,
        now=now,
        details={
            "version_number": current.version_number,
            "version_id": str(current.id),
            "previous_status": proposal.status,
            "next_status": "submitted",
        },
    )
    append_outbox_event(
        connection,
        proposal_submitted(
            proposal_id=proposal.id,
            version_id=current.id,
            version_number=current.version_number,
            department_id=proposal.department_id,
            research_type=proposal.research_type,
            owner_user_id=proposal.owner_user_id,
            actor_user_id=principal.user_id,
            submitted_at=now,
            correlation_id=_correlation_id(),
        ),
        now=now,
    )


def list_proposals(
    connection: Connection,
    principal: Principal,
    *,
    offset: int,
    limit: int,
    statuses: Sequence[str] | None = None,
    research_type: str | None = None,
    semester: SemesterFilter = None,
) -> tuple[list[Proposal], int]:
    """The owner's proposals, or a coordinator's department proposals by status.

    Coordinators get the review queue (``submitted``, oldest submission first) unless
    they ask for other post-submission statuses, which list the latest change first.
    """
    drafting = drafting_department(principal)
    reviewing = reviewing_department(principal)
    if drafting is not None:
        conditions = [
            research_proposals.c.owner_user_id == principal.user_id,
            research_proposals.c.department_id == drafting,
        ]
        if statuses:
            conditions.append(research_proposals.c.status.in_(statuses))
        order = (research_proposals.c.updated_at.desc(), research_proposals.c.id)
    elif reviewing is not None:
        wanted = [status for status in (statuses or ("submitted",)) if status != "draft"]
        # Filtering here, not after retrieval, keeps drafts out of results and counts.
        conditions = [
            research_proposals.c.department_id == reviewing,
            research_proposals.c.status.in_(wanted),
        ]
        order = (
            (research_proposals.c.submitted_at, research_proposals.c.id)
            if wanted == ["submitted"]
            else (research_proposals.c.updated_at.desc(), research_proposals.c.id)
        )
    else:
        return [], 0
    conditions += filter_conditions(
        research_proposals.c.research_type,
        research_proposals.c.semester_id,
        research_type=research_type,
        semester=semester,
    )
    rows = connection.execute(
        select(research_proposals).where(*conditions).order_by(*order).offset(offset).limit(limit)
    ).mappings()
    total = connection.execute(
        select(func.count()).select_from(research_proposals).where(*conditions)
    ).scalar_one()
    return [_proposal(row) for row in rows], total


def list_versions(
    connection: Connection, principal: Principal, proposal: Proposal
) -> Sequence[ProposalVersion]:
    """The revisions the principal may read: all for the owner, the submitted one otherwise."""
    statement = select(proposal_versions).where(proposal_versions.c.proposal_id == proposal.id)
    if audience(principal, proposal) != "owner":
        statement = statement.where(proposal_versions.c.id == proposal.submitted_version_id)
    rows = connection.execute(statement.order_by(proposal_versions.c.version_number)).mappings()
    return [_version(row) for row in rows]


def get_version_by_id(
    connection: Connection, principal: Principal, version_id: UUID
) -> ProposalVersion:
    row = (
        connection.execute(select(proposal_versions).where(proposal_versions.c.id == version_id))
        .mappings()
        .first()
    )
    if row is None:
        raise _not_found()
    version = _version(row)
    proposal = get_proposal(connection, principal, version.proposal_id)
    if audience(principal, proposal) != "owner" and version.id != proposal.submitted_version_id:
        raise _not_found()
    return version


def lock_proposal(connection: Connection, proposal_id: UUID) -> Proposal | None:
    """Lock one proposal row for a state change; callers check visibility themselves."""
    row = (
        connection.execute(
            select(research_proposals)
            .where(research_proposals.c.id == proposal_id)
            .with_for_update()
        )
        .mappings()
        .first()
    )
    return None if row is None else _proposal(row)


def proposals_by_id(connection: Connection, proposal_ids: Sequence[UUID]) -> dict[UUID, Proposal]:
    """Load proposals without a visibility check; callers apply ``audience`` themselves."""
    if not proposal_ids:
        return {}
    rows = connection.execute(
        select(research_proposals).where(research_proposals.c.id.in_(proposal_ids))
    ).mappings()
    return {row["id"]: _proposal(row) for row in rows}


def versions_by_id(
    connection: Connection, version_ids: Sequence[UUID]
) -> dict[UUID, ProposalVersion]:
    """Load revisions the caller has already established visibility for."""
    if not version_ids:
        return {}
    rows = connection.execute(
        select(proposal_versions).where(proposal_versions.c.id.in_(version_ids))
    ).mappings()
    return {row["id"]: _version(row) for row in rows}
