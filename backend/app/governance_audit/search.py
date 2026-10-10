"""Governance audit search (RM-102).

Owner decisions of 2026-10-10, recorded on issue #121: only institution administrators
search the audit. The system administrator sees account, organization and agent records;
the research administrator sees every other record, institution-wide. Visibility, filters
and paging are all applied in one SQL query.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, func, not_, or_, select
from sqlalchemy.sql.elements import ColumnElement

from app.governance_audit.schemas import (
    AuditActorView,
    AuditRecordView,
    AuditTargetView,
)
from app.governance_audit.tables import audit_records
from app.identity.public import Principal, display_names, users_named
from app.system.problems import ApplicationProblem

AUDIT_ROLES = frozenset({"research_administrator", "system_administrator"})
SYSTEM_AUDIT_PREFIXES = ("identity.", "organization.", "agent.")
RESULT_KEYS = ("result", "outcome", "decision", "to_status", "status", "next_status")


def _system_record() -> ColumnElement[bool]:
    return or_(
        *(
            audit_records.c.action.startswith(prefix, autoescape=True)
            for prefix in SYSTEM_AUDIT_PREFIXES
        )
    )


def _result() -> ColumnElement[str]:
    """The first outcome-like detail, else the action's last segment, in lower case."""
    details = audit_records.c.details
    return func.lower(
        func.coalesce(
            *(details[key].as_string() for key in RESULT_KEYS),
            func.regexp_replace(audit_records.c.action, r"^.*\.", ""),
        )
    )


def search_audit_records(
    connection: Connection,
    principal: Principal,
    *,
    action: str | None,
    target_type: str | None,
    target_id: UUID | None,
    actor_user_id: UUID | None,
    actor_role: str | None,
    actor_name: str | None,
    correlation_id: str | None,
    occurred_from: datetime | None,
    occurred_to: datetime | None,
    result: str | None,
    page: int,
    page_size: int,
) -> tuple[list[AuditRecordView], int]:
    role = principal.active_role
    if role is None or role.role_code not in AUDIT_ROLES:
        raise ApplicationProblem(
            403,
            "forbidden",
            "Only research and system administrators can search the audit.",
        )
    result_column = _result()
    filters: list[ColumnElement[bool]] = [
        _system_record() if role.role_code == "system_administrator" else not_(_system_record())
    ]
    if action:
        filters.append(audit_records.c.action.icontains(action, autoescape=True))
    if target_type:
        filters.append(audit_records.c.resource_type == target_type)
    if target_id:
        filters.append(audit_records.c.resource_id == target_id)
    if actor_user_id:
        filters.append(audit_records.c.actor_user_id == actor_user_id)
    if actor_role:
        filters.append(audit_records.c.actor_role == actor_role)
    if actor_name:
        filters.append(audit_records.c.actor_user_id.in_(users_named(actor_name)))
    if correlation_id:
        filters.append(audit_records.c.request_id == correlation_id)
    if occurred_from:
        filters.append(audit_records.c.occurred_at >= occurred_from)
    if occurred_to:
        filters.append(audit_records.c.occurred_at <= occurred_to)
    if result:
        filters.append(result_column == result.lower())

    total = connection.execute(
        select(func.count()).select_from(audit_records).where(*filters)
    ).scalar_one()
    rows = list(
        connection.execute(
            select(audit_records, result_column.label("result"))
            .where(*filters)
            .order_by(audit_records.c.occurred_at.desc(), audit_records.c.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).mappings()
    )
    names = display_names(
        connection, [row["actor_user_id"] for row in rows if row["actor_user_id"] is not None]
    )
    return [
        AuditRecordView(
            id=row["id"],
            actor=AuditActorView(
                user_id=row["actor_user_id"],
                display_name=names.get(row["actor_user_id"]),
                role=row["actor_role"],
            ),
            action=row["action"],
            target=AuditTargetView(type=row["resource_type"], id=row["resource_id"]),
            occurred_at=row["occurred_at"],
            result=row["result"],
            correlation_id=row["request_id"],
            via_agent=row["agent_connection_id"] is not None,
        )
        for row in rows
    ], total
