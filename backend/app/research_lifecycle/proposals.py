"""Proposal drafting: a mutable head backed by immutable, ordered revisions.

Visibility is least-privilege: a draft is readable and editable only by its owner,
acting in an active role with ``workspace.research`` whose scope covers the
proposal's department. Every other caller sees the same outcome as a missing
proposal, so drafts cannot be discovered.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, func, select, update

from app.governance_audit.public import record_audit
from app.identity.public import Capability, Principal
from app.research_lifecycle.tables import proposal_versions, research_proposals

ResearchType = Literal["BSC_PROJECT", "MASTERS_THESIS", "FACULTY_RESEARCH"]


class ProposalRuleError(Exception):
    def __init__(self, kind: Literal["not_found", "conflict"], code: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.code = code
        self.message = message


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


def _visible(principal: Principal, proposal: Proposal) -> bool:
    return (
        proposal.owner_user_id == principal.user_id
        and drafting_department(principal) == proposal.department_id
    )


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
    version_number: int,
) -> None:
    record_audit(
        connection,
        action=action,
        resource_type="research_proposal",
        resource_id=proposal_id,
        actor_user_id=principal.user_id,
        actor_role=None if principal.active_role is None else principal.active_role.role_code,
        occurred_at=now,
        details={"version_number": version_number},
    )


def create_proposal(
    connection: Connection,
    principal: Principal,
    *,
    research_type: ResearchType,
    content: RevisionContent,
    now: datetime,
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
        version_number=1,
    )
    return proposal_id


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
    if not _visible(principal, proposal):
        raise _not_found()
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
    if proposal.status != "draft":
        raise ProposalRuleError(
            "conflict", "proposal_not_editable", "Only draft proposals can be revised."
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
        version_number=number,
    )
    return number


def list_proposals(
    connection: Connection, principal: Principal, *, offset: int, limit: int
) -> tuple[list[Proposal], int]:
    department_id = drafting_department(principal)
    if department_id is None:
        return [], 0
    conditions = (
        research_proposals.c.owner_user_id == principal.user_id,
        research_proposals.c.department_id == department_id,
    )
    rows = connection.execute(
        select(research_proposals)
        .where(*conditions)
        .order_by(research_proposals.c.updated_at.desc(), research_proposals.c.id)
        .offset(offset)
        .limit(limit)
    ).mappings()
    total = connection.execute(
        select(func.count()).select_from(research_proposals).where(*conditions)
    ).scalar_one()
    return [_proposal(row) for row in rows], total


def list_versions(connection: Connection, proposal: Proposal) -> Sequence[ProposalVersion]:
    rows = connection.execute(
        select(proposal_versions)
        .where(proposal_versions.c.proposal_id == proposal.id)
        .order_by(proposal_versions.c.version_number)
    ).mappings()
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
    get_proposal(connection, principal, version.proposal_id)
    return version
