"""Curated research areas and technologies (RM-095).

A Research Administrator adds, renames, deactivates and reactivates terms. Nothing is
deleted:

- A deactivated term cannot be newly chosen. Import reconciliation and publication
  options list active terms only.
- A deactivated term stays on the works already verified with it, in coverage, the graph
  and area exploration (decision D1).
- Codes are generated from the first name and never change (D4).
- Names are unique per list under the key historical import matches them by (spaces
  collapsed, case folded), so an import label can never fit two terms.

Renaming an area changes what the graph shows, so the works that use it are queued for
re-projection. Public records keep the names copied when they were approved.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, Table, func, select, text, update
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

Kind = Literal["research-areas", "technologies"]
_NON_CODE = re.compile(r"[^A-Z0-9]+")


@dataclass(frozen=True, slots=True)
class _List:
    terms: Table
    links: Table
    foreign_key: str
    resource_type: str


_LISTS: dict[str, _List] = {
    "research-areas": _List(
        research_areas, research_work_areas, "research_area_id", "research_area"
    ),
    "technologies": _List(technologies, research_work_technologies, "technology_id", "technology"),
}


class TaxonomyRuleError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class TaxonomyTerm:
    id: UUID
    code: str
    name: str
    active: bool
    created_at: datetime
    verified_works: int


def clean_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not 2 <= len(cleaned) <= 160:
        raise TaxonomyRuleError(422, "invalid_term_name", "Use a name of 2 to 160 characters.")
    return cleaned


def name_key(name: str) -> str:
    """The key historical import reconciliation matches a term's name by."""
    return " ".join(name.split()).casefold()


def code_for(name: str) -> str:
    """`Building energy` becomes `BUILDING-ENERGY`; accents fold to plain letters."""
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    code = _NON_CODE.sub("-", folded.upper()).strip("-")[:76].strip("-")
    return code if len(code) >= 2 else "TERM"


def _terms(connection: Connection, kind: Kind, *conditions: Any) -> list[TaxonomyTerm]:
    spec = _LISTS[kind]
    usage = (
        select(func.count(func.distinct(spec.links.c.research_work_id)))
        .where(
            spec.links.c[spec.foreign_key] == spec.terms.c.id,
            spec.links.c.validation_state == "VERIFIED",
        )
        .scalar_subquery()
    )
    rows = connection.execute(
        select(spec.terms, usage.label("verified_works"))
        .where(*conditions)
        .order_by(func.lower(spec.terms.c.name), spec.terms.c.id)
    ).mappings()
    return [
        TaxonomyTerm(
            row["id"],
            row["code"],
            row["name"],
            row["active"],
            row["created_at"],
            int(row["verified_works"]),
        )
        for row in rows
    ]


def list_terms(connection: Connection, kind: Kind) -> list[TaxonomyTerm]:
    return _terms(connection, kind)


def _get(connection: Connection, kind: Kind, term_id: UUID) -> TaxonomyTerm:
    found = _terms(connection, kind, _LISTS[kind].terms.c.id == term_id)
    if not found:
        raise TaxonomyRuleError(404, "not_found", "Resource not found.")
    return found[0]


def _name_taken(
    connection: Connection, kind: Kind, name: str, *, other_than: UUID | None = None
) -> bool:
    """Whether another term has the same import key.

    The `lower(name)` index can't express case folding, so the check runs in Python
    while the list is locked against other writers until the transaction ends.
    """
    terms = _LISTS[kind].terms
    if connection.dialect.name == "postgresql":
        connection.execute(text(f"LOCK TABLE {terms.name} IN SHARE ROW EXCLUSIVE MODE"))
    key = name_key(name)
    rows = connection.execute(select(terms.c.id, terms.c.name)).all()
    return any(row.id != other_than and name_key(row.name) == key for row in rows)


def _name_conflict() -> TaxonomyRuleError:
    return TaxonomyRuleError(409, "term_name_in_use", "A term with this name already exists.")


def _audit(
    connection: Connection,
    actor: Principal,
    kind: Kind,
    *,
    action: str,
    term_id: UUID,
    details: dict[str, Any],
    now: datetime,
) -> None:
    record_audit(
        connection,
        action=action,
        resource_type=_LISTS[kind].resource_type,
        resource_id=term_id,
        actor_user_id=actor.user_id,
        actor_role=None if actor.active_role is None else actor.active_role.role_code,
        occurred_at=now,
        details=details,
    )


def create_term(
    connection: Connection, actor: Principal, kind: Kind, *, name: str, now: datetime
) -> TaxonomyTerm:
    cleaned = clean_name(name)
    terms = _LISTS[kind].terms
    if _name_taken(connection, kind, cleaned):
        raise _name_conflict()
    base = code_for(cleaned)
    taken = set(
        connection.execute(
            select(terms.c.code).where(
                (terms.c.code == base) | terms.c.code.like(base.replace("_", r"\_") + "-%")
            )
        ).scalars()
    )
    code = base
    suffix = 2
    while code in taken:
        code = f"{base}-{suffix}"
        suffix += 1
    term_id = uuid4()
    try:
        with connection.begin_nested():
            connection.execute(
                terms.insert().values(
                    id=term_id, code=code, name=cleaned, active=True, created_at=now
                )
            )
    except IntegrityError as error:
        # A concurrent request took the same name or code.
        raise _name_conflict() from error
    _audit(
        connection,
        actor,
        kind,
        action="taxonomy.term_created",
        term_id=term_id,
        details={"code": code, "name": cleaned},
        now=now,
    )
    return _get(connection, kind, term_id)


def update_term(
    connection: Connection,
    actor: Principal,
    kind: Kind,
    term_id: UUID,
    *,
    name: str | None,
    active: bool | None,
    now: datetime,
) -> TaxonomyTerm:
    spec = _LISTS[kind]
    current = (
        connection.execute(select(spec.terms).where(spec.terms.c.id == term_id).with_for_update())
        .mappings()
        .first()
    )
    if current is None:
        raise TaxonomyRuleError(404, "not_found", "Resource not found.")
    changes: dict[str, Any] = {}
    if name is not None:
        cleaned = clean_name(name)
        if cleaned != current["name"]:
            if _name_taken(connection, kind, cleaned, other_than=term_id):
                raise _name_conflict()
            changes["name"] = cleaned
    if active is not None and active != current["active"]:
        changes["active"] = active
    if not changes:
        return _get(connection, kind, term_id)
    try:
        with connection.begin_nested():
            connection.execute(
                update(spec.terms).where(spec.terms.c.id == term_id).values(**changes)
            )
    except IntegrityError as error:
        raise _name_conflict() from error
    _audit(
        connection,
        actor,
        kind,
        action="taxonomy.term_updated",
        term_id=term_id,
        details={"before": {key: current[key] for key in changes}, "after": changes},
        now=now,
    )
    if kind == "research-areas" and "name" in changes:
        # The graph shows area names: re-project every work verified with this area.
        correlation_id = uuid4()
        work_ids = connection.execute(
            select(research_work_areas.c.research_work_id)
            .where(
                research_work_areas.c.research_area_id == term_id,
                research_work_areas.c.validation_state == "VERIFIED",
            )
            .distinct()
        ).scalars()
        for work_id in list(work_ids):
            queue_graph_projection(connection, work_id, correlation_id=correlation_id, now=now)
    return _get(connection, kind, term_id)


__all__ = [
    "Kind",
    "TaxonomyRuleError",
    "TaxonomyTerm",
    "code_for",
    "create_term",
    "list_terms",
    "update_term",
]
