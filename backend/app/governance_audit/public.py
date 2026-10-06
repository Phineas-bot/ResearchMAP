"""Public interface of the governance-audit module.

Callers record audit evidence inside the transaction that performs the audited
change, so the change and its evidence commit or roll back together. Details must
never contain secrets, password material, tokens, or document content.
"""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, select

from app.governance_audit.tables import audit_records
from app.system.observability import current_correlation_id

# RM-098: the agent connection a request runs for. Every record written in that scope is
# marked "via agent", whichever module writes it, so no domain code has to know.
_agent_connection: ContextVar[UUID | None] = ContextVar(
    "researchmap_agent_connection", default=None
)


@contextmanager
def agent_audit_scope(connection_id: UUID) -> Generator[None]:
    """Mark every audit record written in this scope as made through this agent connection."""
    token = _agent_connection.set(connection_id)
    try:
        yield
    finally:
        _agent_connection.reset(token)


@dataclass(frozen=True, slots=True)
class AuditRecord:
    id: UUID
    occurred_at: datetime
    actor_user_id: UUID | None
    actor_role: str | None
    action: str
    resource_type: str
    resource_id: UUID | None
    request_id: str | None
    details: Mapping[str, Any]
    agent_connection_id: UUID | None = None


def record_audit(
    connection: Connection,
    *,
    action: str,
    resource_type: str,
    resource_id: UUID | None,
    actor_user_id: UUID | None,
    actor_role: str | None,
    occurred_at: datetime,
    details: Mapping[str, Any] | None = None,
) -> UUID:
    record_id = uuid4()
    connection.execute(
        audit_records.insert().values(
            id=record_id,
            occurred_at=occurred_at,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            request_id=current_correlation_id(),
            details=dict(details or {}),
            agent_connection_id=_agent_connection.get(),
        )
    )
    return record_id


def audit_trail(connection: Connection, *, resource_id: UUID) -> list[AuditRecord]:
    rows = connection.execute(
        select(audit_records)
        .where(audit_records.c.resource_id == resource_id)
        .order_by(audit_records.c.occurred_at, audit_records.c.id)
    ).mappings()
    return [
        AuditRecord(
            id=row["id"],
            occurred_at=row["occurred_at"],
            actor_user_id=row["actor_user_id"],
            actor_role=row["actor_role"],
            action=row["action"],
            resource_type=row["resource_type"],
            resource_id=row["resource_id"],
            request_id=row["request_id"],
            details=row["details"],
            agent_connection_id=row["agent_connection_id"],
        )
        for row in rows
    ]
