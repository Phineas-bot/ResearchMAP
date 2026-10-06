from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, RowMapping, select
from sqlalchemy.sql.elements import ColumnElement

from app.governance_audit.schemas import (
    AuditActorView,
    AuditRecordView,
    AuditTargetView,
)
from app.governance_audit.tables import audit_records
from app.identity.public import Principal, display_names
from app.research_lifecycle.public import proposal_access, work_access
from app.system.problems import ApplicationProblem

GOVERNANCE_ROLES = frozenset(
    {
        "department_coordinator",
        "faculty_administrator",
        "research_administrator",
        "system_administrator",
    }
)
SYSTEM_AUDIT_PREFIXES = ("identity.", "organization.")
RESULT_KEYS = ("result", "outcome", "decision", "to_status", "status", "next_status")


def _result(action: str, details: Mapping[str, object]) -> str:
    for key in RESULT_KEYS:
        value = details.get(key)
        if value is not None:
            return str(value).lower()
    return action.rsplit(".", 1)[-1].lower()


def _uuid_detail(details: Mapping[str, object], key: str) -> UUID | None:
    value = details.get(key)
    if value is None:
        return None
    try:
        return UUID(str(value))
    except ValueError:
        return None


def _visible(
    connection: Connection, principal: Principal, row: RowMapping, *, now: datetime
) -> bool:
    role = principal.active_role
    if role is None or role.role_code not in GOVERNANCE_ROLES:
        return False
    if role.role_code == "system_administrator":
        return row["action"].startswith(SYSTEM_AUDIT_PREFIXES)

    resource_id = row["resource_id"]
    if resource_id is not None and row["resource_type"] == "research_proposal":
        return resource_id in proposal_access(connection, principal, [resource_id])
    if resource_id is not None and row["resource_type"] == "research_work":
        return work_access(connection, principal, resource_id, now=now) is not None

    details = row["details"]
    work_id = _uuid_detail(details, "research_work_id")
    if work_id is not None and work_access(connection, principal, work_id, now=now) is not None:
        return True
    proposal_id = _uuid_detail(details, "proposal_id")
    if proposal_id is not None:
        return proposal_id in proposal_access(connection, principal, [proposal_id])

    department_id = _uuid_detail(details, "department_id")
    faculty_id = _uuid_detail(details, "faculty_id")
    if role.role_code == "department_coordinator":
        return department_id is not None and department_id == role.scope.department_id
    if role.role_code == "faculty_administrator":
        return faculty_id is not None and faculty_id == role.scope.faculty_id
    # Institution-scoped research administrators see governance evidence that has an
    # explicit academic scope; identity administration remains separate.
    return role.role_code == "research_administrator" and (
        work_id is not None
        or proposal_id is not None
        or department_id is not None
        or faculty_id is not None
    )


def search_audit_records(
    connection: Connection,
    principal: Principal,
    *,
    action: str | None,
    target_type: str | None,
    target_id: UUID | None,
    actor_user_id: UUID | None,
    correlation_id: str | None,
    occurred_from: datetime | None,
    occurred_to: datetime | None,
    result: str | None,
    page: int,
    page_size: int,
    now: datetime,
) -> tuple[list[AuditRecordView], int]:
    role = principal.active_role
    if role is None or role.role_code not in GOVERNANCE_ROLES:
        raise ApplicationProblem(
            403,
            "forbidden",
            "Your active role does not allow governance audit search.",
        )
    filters: list[ColumnElement[bool]] = []
    if action:
        filters.append(audit_records.c.action.ilike(f"%{action}%"))
    if target_type:
        filters.append(audit_records.c.resource_type == target_type)
    if target_id:
        filters.append(audit_records.c.resource_id == target_id)
    if actor_user_id:
        filters.append(audit_records.c.actor_user_id == actor_user_id)
    if correlation_id:
        filters.append(audit_records.c.request_id == correlation_id)
    if occurred_from:
        filters.append(audit_records.c.occurred_at >= occurred_from)
    if occurred_to:
        filters.append(audit_records.c.occurred_at <= occurred_to)
    rows = list(
        connection.execute(
            select(audit_records)
            .where(*filters)
            .order_by(audit_records.c.occurred_at.desc(), audit_records.c.id.desc())
        ).mappings()
    )
    visible = [row for row in rows if _visible(connection, principal, row, now=now)]
    if result:
        wanted = result.lower()
        visible = [row for row in visible if _result(row["action"], row["details"]) == wanted]
    total = len(visible)
    start = (page - 1) * page_size
    selected = visible[start : start + page_size]
    names = display_names(
        connection, [row["actor_user_id"] for row in selected if row["actor_user_id"] is not None]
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
            result=_result(row["action"], row["details"]),
            correlation_id=row["request_id"],
            via_agent=row["agent_connection_id"] is not None,
        )
        for row in selected
    ], total
