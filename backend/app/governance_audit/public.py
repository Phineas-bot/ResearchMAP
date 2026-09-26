"""Public interface of the governance-audit module.

Callers record audit evidence inside the transaction that performs the audited
change, so the change and its evidence commit or roll back together. Details must
never contain secrets, password material, tokens, or document content.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, select

from app.governance_audit.tables import audit_records
from app.system.observability import current_correlation_id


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
        )
        for row in rows
    ]
