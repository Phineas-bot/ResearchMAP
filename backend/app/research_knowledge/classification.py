"""Researchers propose what their ResearchWork is about (RM-096, RM-101).

- The lead researcher or a co-researcher, acting as a researcher, proposes active
  research areas and technologies.
- A technology is ``VERIFIED`` as soon as it is proposed, with the proposer recorded as
  its validator (owner decision, 2026-10-08). Nobody reviews, rejects or removes it.
- A research area is ``UNVERIFIED`` until the work's assigned supervisor, acting in the
  Supervisor role, verifies or rejects it; it can be withdrawn until then. A work with
  no eligible supervisor keeps its proposals waiting, and says so. A decision records
  the decider, the time and an optional note; the supervisor may reverse it later.
- A rejected research area can't be proposed again for the same work (decision D1), so
  decided entries stay as history. Verifying needs an active term; rejecting doesn't
  (D2). A technology left unverified or rejected before RM-101, or recorded by another
  source, is verified when a researcher proposes it, since technologies are no longer
  reviewed.
- Only ``VERIFIED`` entries reach coverage, the graph, area exploration and publication
  options. Changes to what is verified re-project the work's graph.
- AI suggestions are never written here: a person submits every proposal and decision.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, Table, delete, select, update
from sqlalchemy.exc import IntegrityError

from app.governance_audit.public import record_audit
from app.identity.public import Principal
from app.research_knowledge.graph_state import queue_graph_projection
from app.research_knowledge.tables import (
    research_areas,
    research_work_areas,
    research_work_technologies,
    technologies,
)
from app.research_lifecycle.public import WorkAccess, work_access

Kind = Literal["research-areas", "technologies"]
State = Literal["UNVERIFIED", "VERIFIED", "REJECTED"]
Decision = Literal["VERIFY", "REJECT"]
SOURCE_TYPE = "RESEARCHER_PROPOSAL"
_DECIDED: dict[Decision, State] = {"VERIFY": "VERIFIED", "REJECT": "REJECTED"}


@dataclass(frozen=True, slots=True)
class _List:
    links: Table
    terms: Table
    foreign_key: str
    resource_type: str


_LISTS: dict[Kind, _List] = {
    "research-areas": _List(
        research_work_areas, research_areas, "research_area_id", "research_work_area"
    ),
    "technologies": _List(
        research_work_technologies, technologies, "technology_id", "research_work_technology"
    ),
}


class ClassificationRuleError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _not_found() -> ClassificationRuleError:
    return ClassificationRuleError(404, "not_found", "Resource not found.")


@dataclass(frozen=True, slots=True)
class Entry:
    id: UUID
    kind: Kind
    term_id: UUID
    term_code: str
    term_name: str
    term_active: bool
    state: State
    source_type: str
    proposed_by: UUID | None
    proposed_at: datetime
    decided_by: UUID | None
    decided_at: datetime | None
    note: str | None


@dataclass(frozen=True, slots=True)
class TermOption:
    id: UUID
    name: str


@dataclass(frozen=True, slots=True)
class WorkClassifications:
    research_areas: tuple[Entry, ...]
    technologies: tuple[Entry, ...]
    can_propose: bool
    # Whether the caller may verify or reject research areas.
    can_decide: bool
    # No eligible supervisor is assigned, so research areas wait for one.
    awaiting_supervisor: bool
    # The active terms a researcher may propose; empty for anyone else.
    area_options: tuple[TermOption, ...]
    technology_options: tuple[TermOption, ...]


def proposal_refusal(access: WorkAccess) -> ClassificationRuleError | None:
    if not access.as_participant:
        return ClassificationRuleError(
            403,
            "classification_proposal_not_permitted",
            "Only the work's researchers propose its research areas and technologies.",
        )
    return None


def decision_refusal(access: WorkAccess, kind: Kind) -> ClassificationRuleError | None:
    if kind == "technologies":
        return ClassificationRuleError(
            409,
            "technology_not_reviewed",
            "Technologies are verified when a researcher proposes them; nobody reviews them.",
        )
    if "supervisor" not in access.positions:
        return ClassificationRuleError(
            403,
            "classification_decision_not_permitted",
            "Only the work's assigned supervisor verifies its research areas."
            if access.has_supervisor
            else "Only the work's assigned supervisor verifies its research areas, and none "
            "is assigned yet.",
        )
    if access.participates:
        return ClassificationRuleError(
            403,
            "classification_self_decision_forbidden",
            "You take part in this work, so someone else verifies its classifications.",
        )
    return None


def _access(
    connection: Connection, principal: Principal, work_id: UUID, *, now: datetime
) -> WorkAccess:
    access = work_access(connection, principal, work_id, now=now)
    if access is None:
        raise _not_found()
    return access


def _entries(connection: Connection, kind: Kind, condition: Any) -> tuple[Entry, ...]:
    spec = _LISTS[kind]
    links, terms = spec.links, spec.terms
    rows = connection.execute(
        select(links, terms.c.code, terms.c.name, terms.c.active)
        .join(terms, terms.c.id == links.c[spec.foreign_key])
        .where(condition)
        .order_by(terms.c.name, links.c.id)
    ).mappings()
    return tuple(
        Entry(
            id=row["id"],
            kind=kind,
            term_id=row[spec.foreign_key],
            term_code=row["code"],
            term_name=row["name"],
            term_active=row["active"],
            state=row["validation_state"],
            source_type=row["source_type"],
            proposed_by=row["proposed_by"],
            proposed_at=row["created_at"],
            decided_by=row["validated_by"],
            decided_at=row["validated_at"],
            note=row["decision_note"],
        )
        for row in rows
    )


def _entry(connection: Connection, kind: Kind, entry_id: UUID) -> Entry:
    found = _entries(connection, kind, _LISTS[kind].links.c.id == entry_id)
    assert found
    return found[0]


def _options(connection: Connection, kind: Kind) -> tuple[TermOption, ...]:
    terms = _LISTS[kind].terms
    rows = connection.execute(
        select(terms.c.id, terms.c.name)
        .where(terms.c.active.is_(True))
        .order_by(terms.c.name, terms.c.id)
    )
    return tuple(TermOption(row.id, row.name) for row in rows)


def work_classifications(
    connection: Connection, principal: Principal, work_id: UUID, *, now: datetime
) -> WorkClassifications:
    """Every entry, decided or not, for anyone who can see the work."""
    access = _access(connection, principal, work_id, now=now)
    can_propose = proposal_refusal(access) is None
    return WorkClassifications(
        research_areas=_entries(
            connection, "research-areas", research_work_areas.c.research_work_id == work_id
        ),
        technologies=_entries(
            connection, "technologies", research_work_technologies.c.research_work_id == work_id
        ),
        can_propose=can_propose,
        can_decide=decision_refusal(access, "research-areas") is None,
        awaiting_supervisor=not access.has_supervisor,
        area_options=_options(connection, "research-areas") if can_propose else (),
        technology_options=_options(connection, "technologies") if can_propose else (),
    )


def _audit(
    connection: Connection,
    principal: Principal,
    entry: Entry,
    *,
    action: str,
    work_id: UUID,
    now: datetime,
    **details: Any,
) -> None:
    record_audit(
        connection,
        action=action,
        resource_type=_LISTS[entry.kind].resource_type,
        resource_id=entry.id,
        actor_user_id=principal.user_id,
        actor_role=None if principal.active_role is None else principal.active_role.role_code,
        occurred_at=now,
        details={
            "research_work_id": str(work_id),
            "kind": entry.kind,
            "term_id": str(entry.term_id),
            "term_name": entry.term_name,
            **details,
        },
    )


def propose(
    connection: Connection,
    principal: Principal,
    work_id: UUID,
    kind: Kind,
    term_id: UUID,
    *,
    now: datetime,
) -> Entry:
    access = _access(connection, principal, work_id, now=now)
    if (refusal := proposal_refusal(access)) is not None:
        raise refusal
    spec = _LISTS[kind]
    term = connection.execute(select(spec.terms.c.active).where(spec.terms.c.id == term_id)).first()
    if term is None or not term.active:
        raise ClassificationRuleError(422, "invalid_term", "Choose an active term from the list.")
    existing = connection.execute(
        select(spec.links.c.id, spec.links.c.validation_state)
        .where(
            spec.links.c.research_work_id == work_id,
            spec.links.c[spec.foreign_key] == term_id,
        )
        .with_for_update()
    ).first()
    if kind == "technologies" and existing is not None and existing.validation_state != "VERIFIED":
        return _reinstate(connection, principal, work_id, existing.id, now=now)
    if existing is not None and existing.validation_state == "REJECTED":
        raise ClassificationRuleError(
            409,
            "classification_rejected",
            "This research area was rejected for this work. Its supervisor can reconsider it.",
        )
    if existing is not None:
        raise _exists()
    verified = kind == "technologies"
    entry_id = uuid4()
    try:
        with connection.begin_nested():
            connection.execute(
                spec.links.insert().values(
                    id=entry_id,
                    research_work_id=work_id,
                    **{spec.foreign_key: term_id},
                    source_type=SOURCE_TYPE,
                    source_record_id=work_id,
                    validation_state="VERIFIED" if verified else "UNVERIFIED",
                    proposed_by=principal.user_id,
                    created_at=now,
                    # A technology is verified by its proposal (RM-101).
                    validated_by=principal.user_id if verified else None,
                    validated_at=now if verified else None,
                )
            )
    except IntegrityError as error:
        # A concurrent request proposed the same term.
        raise _exists() from error
    entry = _entry(connection, kind, entry_id)
    _audit(
        connection,
        principal,
        entry,
        action="classification.proposed",
        work_id=work_id,
        now=now,
        state=entry.state,
    )
    if verified:
        queue_graph_projection(connection, work_id, correlation_id=uuid4(), now=now)
    return entry


def _reinstate(
    connection: Connection, principal: Principal, work_id: UUID, entry_id: UUID, *, now: datetime
) -> Entry:
    """Verify an existing technology entry, now that a researcher proposes it.

    It was rejected or left unverified before RM-101, or recorded by another source; the
    researcher's proposal makes it theirs. Its source stays as recorded.
    """
    links = _LISTS["technologies"].links
    before = _entry(connection, "technologies", entry_id).state
    connection.execute(
        update(links)
        .where(links.c.id == entry_id)
        .values(
            validation_state="VERIFIED",
            proposed_by=principal.user_id,
            validated_by=principal.user_id,
            validated_at=now,
            decision_note=None,
        )
    )
    entry = _entry(connection, "technologies", entry_id)
    _audit(
        connection,
        principal,
        entry,
        action="classification.proposed",
        work_id=work_id,
        now=now,
        state=entry.state,
        before=before,
    )
    queue_graph_projection(connection, work_id, correlation_id=uuid4(), now=now)
    return entry


def _exists() -> ClassificationRuleError:
    return ClassificationRuleError(
        409, "classification_exists", "This term is already proposed or verified for this work."
    )


def _locked(connection: Connection, kind: Kind, work_id: UUID, entry_id: UUID) -> Entry:
    links = _LISTS[kind].links
    found = connection.execute(
        select(links.c.id)
        .where(links.c.id == entry_id, links.c.research_work_id == work_id)
        .with_for_update()
    ).first()
    if found is None:
        raise _not_found()
    return _entry(connection, kind, entry_id)


def withdraw(
    connection: Connection,
    principal: Principal,
    work_id: UUID,
    kind: Kind,
    entry_id: UUID,
    *,
    now: datetime,
) -> None:
    """A researcher withdraws a research area nobody has decided yet.

    Technologies are verified on proposal, so they are never withdrawn.
    """
    access = _access(connection, principal, work_id, now=now)
    if (refusal := proposal_refusal(access)) is not None:
        raise refusal
    entry = _locked(connection, kind, work_id, entry_id)
    if kind == "technologies" and entry.state == "VERIFIED":
        raise ClassificationRuleError(
            409,
            "technology_not_reviewed",
            "A technology stays on the work once proposed; nobody removes it.",
        )
    if entry.state != "UNVERIFIED":
        raise ClassificationRuleError(
            409, "classification_decided", "A decided classification can't be withdrawn."
        )
    links = _LISTS[kind].links
    connection.execute(delete(links).where(links.c.id == entry_id))
    _audit(
        connection, principal, entry, action="classification.withdrawn", work_id=work_id, now=now
    )


def decide(
    connection: Connection,
    principal: Principal,
    work_id: UUID,
    kind: Kind,
    entry_id: UUID,
    *,
    decision: Decision,
    note: str | None,
    now: datetime,
) -> Entry:
    """The assigned supervisor verifies or rejects a research area, or reverses that."""
    access = _access(connection, principal, work_id, now=now)
    if (refusal := decision_refusal(access, kind)) is not None:
        raise refusal
    entry = _locked(connection, kind, work_id, entry_id)
    target = _DECIDED[decision]
    if entry.state == target:
        raise ClassificationRuleError(
            409,
            "classification_already_decided",
            f"This classification is already {target.lower()}.",
        )
    if target == "VERIFIED" and not entry.term_active:
        raise ClassificationRuleError(
            422,
            "term_inactive",
            "This term is no longer active, so it can't be verified. You can reject it.",
        )
    cleaned = None if note is None else " ".join(note.split()) or None
    links = _LISTS[kind].links
    connection.execute(
        update(links)
        .where(links.c.id == entry_id)
        .values(
            validation_state=target,
            validated_by=principal.user_id,
            validated_at=now,
            decision_note=cleaned,
        )
    )
    decided = _entry(connection, kind, entry_id)
    _audit(
        connection,
        principal,
        decided,
        action=f"classification.{target.lower()}",
        work_id=work_id,
        now=now,
        before=entry.state,
        after=target,
        note=cleaned,
    )
    if "VERIFIED" in (entry.state, target):
        # What the work is verified to be about changed: re-project its graph.
        queue_graph_projection(connection, work_id, correlation_id=uuid4(), now=now)
    return decided
