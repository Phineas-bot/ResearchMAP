"""Decisions an agent prepares, which run only when the user confirms them (ADR-016).

An agent may reach every academic, publication and authorization decision its user's role
can make, but it never makes one: the tool stores the exact request and returns a link.
The user opens it in ResearchMAP, signed in, and confirms or declines that exact action.
Confirming is the final click: the request then runs at once as the user, in the
connection's role. Unconfirmed actions expire after a day, and revoking the connection
cancels them.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, select, update

from app.agents.catalogue import BY_NAME
from app.agents.tables import agent_actions
from app.agents.tools import SECRET_FIELDS, without_secrets
from app.governance_audit.public import record_audit
from app.identity.public import (
    AgentConnectionLabel,
    Principal,
    agent_connection_labels,
    live_agent_connection_owner,
)

# Decision D10: a prepared action waits at most a day for its user.
ACTION_TTL = timedelta(hours=24)
_OPEN = ("PENDING",)


class AgentActionError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class AgentAction:
    id: UUID
    connection_id: UUID
    user_id: UUID
    client_name: str | None
    # The role the action runs in: the connection's.
    role_code: str
    role_name: str
    tool: str
    description: str
    method: str
    path: str
    query: list[list[str]]
    body: Any
    idempotency_key: str
    status: str
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None
    result_status: int | None
    result: Any

    @property
    def shown_body(self) -> Any:
        """The values as the user sees them: secrets hidden."""
        return without_secrets(self.body)


def _not_found() -> AgentActionError:
    return AgentActionError(404, "not_found", "Resource not found.")


def _scrubbed(body: Any) -> Any:
    """The body without secret values, kept for the record once the action is decided."""
    if isinstance(body, dict):
        return {key: _scrubbed(value) for key, value in body.items() if key not in SECRET_FIELDS}
    if isinstance(body, list):
        return [_scrubbed(item) for item in body]
    return body


def _row_to_action(row: Any, label: AgentConnectionLabel | None) -> AgentAction:
    operation = BY_NAME.get(row["tool"])
    return AgentAction(
        id=row["id"],
        connection_id=row["connection_id"],
        user_id=row["user_id"],
        client_name=None if label is None else label.client_name,
        role_code="" if label is None else label.role_code,
        role_name="" if label is None else label.role_name,
        tool=row["tool"],
        description="" if operation is None else operation.description,
        method=row["method"],
        path=row["path"],
        query=[list(pair) for pair in row["query"]],
        body=row["body"],
        idempotency_key=row["idempotency_key"],
        status=row["status"],
        created_at=row["created_at"],
        expires_at=row["expires_at"],
        decided_at=row["decided_at"],
        result_status=row["result_status"],
        result=row["result"],
    )


def _select() -> Any:
    return select(agent_actions)


def _actions(connection: Connection, rows: list[Any]) -> list[AgentAction]:
    labels = agent_connection_labels(connection, [row["connection_id"] for row in rows])
    return [_row_to_action(row, labels.get(row["connection_id"])) for row in rows]


def _audit(
    connection: Connection,
    *,
    action: str,
    user_id: UUID,
    role_code: str | None,
    action_id: UUID,
    now: datetime,
    details: dict[str, Any],
) -> None:
    record_audit(
        connection,
        action=action,
        resource_type="agent_action",
        resource_id=action_id,
        actor_user_id=user_id,
        actor_role=role_code,
        occurred_at=now,
        details=details,
    )


def prepare_action(
    connection: Connection,
    *,
    connection_id: UUID,
    user_id: UUID,
    role_code: str,
    tool: str,
    method: str,
    path: str,
    query: list[tuple[str, str]],
    body: Any,
    idempotency_key: str,
    now: datetime,
) -> AgentAction:
    action_id = uuid4()
    connection.execute(
        agent_actions.insert().values(
            id=action_id,
            connection_id=connection_id,
            user_id=user_id,
            tool=tool,
            method=method,
            path=path,
            query=[list(pair) for pair in query],
            body=body,
            idempotency_key=idempotency_key,
            status="PENDING",
            created_at=now,
            expires_at=now + ACTION_TTL,
        )
    )
    _audit(
        connection,
        action="agent.action_prepared",
        user_id=user_id,
        role_code=role_code,
        action_id=action_id,
        now=now,
        details={"tool": tool, "method": method, "path": path},
    )
    return get_action(connection, action_id, user_id=user_id, now=now)


def _settle(connection: Connection, row: Any, *, now: datetime) -> Any:
    """Expire or cancel a pending action that can no longer run; returns the fresh row."""
    if row["status"] != "PENDING":
        return row
    if row["expires_at"] <= now:
        status = "EXPIRED"
    elif live_agent_connection_owner(connection, row["connection_id"], now=now) != row["user_id"]:
        status = "CANCELLED"
    else:
        return row
    connection.execute(
        update(agent_actions)
        .where(agent_actions.c.id == row["id"], agent_actions.c.status == "PENDING")
        .values(status=status, decided_at=now, body=_scrubbed(row["body"]))
    )
    return connection.execute(_select().where(agent_actions.c.id == row["id"])).mappings().one()


def get_action(
    connection: Connection, action_id: UUID, *, user_id: UUID, now: datetime
) -> AgentAction:
    row = (
        connection.execute(
            _select().where(agent_actions.c.id == action_id, agent_actions.c.user_id == user_id)
        )
        .mappings()
        .first()
    )
    if row is None:
        raise _not_found()
    return _actions(connection, [_settle(connection, row, now=now)])[0]


def list_actions(
    connection: Connection, user_id: UUID, *, pending_only: bool, now: datetime
) -> list[AgentAction]:
    statement = _select().where(agent_actions.c.user_id == user_id)
    if pending_only:
        statement = statement.where(agent_actions.c.status.in_(_OPEN))
    rows = connection.execute(
        statement.order_by(agent_actions.c.created_at.desc(), agent_actions.c.id).limit(200)
    ).mappings()
    actions = _actions(connection, [_settle(connection, row, now=now) for row in list(rows)])
    if pending_only:
        actions = [item for item in actions if item.status == "PENDING"]
    return actions


def get_action_for_connection(
    connection: Connection, action_id: UUID, *, connection_id: UUID, now: datetime
) -> AgentAction:
    """What an agent may know about an action it prepared: its own, nothing else."""
    row = (
        connection.execute(
            _select().where(
                agent_actions.c.id == action_id, agent_actions.c.connection_id == connection_id
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise _not_found()
    return _actions(connection, [_settle(connection, row, now=now)])[0]


def cancel_action_for_connection(
    connection: Connection, action_id: UUID, *, connection_id: UUID, now: datetime
) -> AgentAction:
    """The agent takes back an action it prepared, before the user decided it."""
    found = get_action_for_connection(connection, action_id, connection_id=connection_id, now=now)
    if found.status != "PENDING":
        raise AgentActionError(409, "agent_action_decided", "This action is no longer pending.")
    connection.execute(
        update(agent_actions)
        .where(agent_actions.c.id == action_id, agent_actions.c.status == "PENDING")
        .values(status="CANCELLED", decided_at=now, body=_scrubbed(found.body))
    )
    return get_action_for_connection(connection, action_id, connection_id=connection_id, now=now)


def claim_for_confirmation(
    connection: Connection, principal: Principal, action_id: UUID, *, now: datetime
) -> AgentAction:
    """The user confirms: mark the action running, so it can only run once."""
    found = get_action(connection, action_id, user_id=principal.user_id, now=now)
    if found.status != "PENDING":
        raise AgentActionError(
            409, "agent_action_decided", "This action was already decided, expired or cancelled."
        )
    claimed = connection.execute(
        update(agent_actions)
        .where(agent_actions.c.id == action_id, agent_actions.c.status == "PENDING")
        .values(status="RUNNING", decided_at=now)
    ).rowcount
    if claimed != 1:
        raise AgentActionError(409, "agent_action_decided", "This action was already decided.")
    return found


def finish_confirmed(
    connection: Connection,
    principal: Principal,
    action: AgentAction,
    *,
    result_status: int,
    result: Any,
    now: datetime,
) -> AgentAction:
    status = "COMPLETED" if result_status < 400 else "FAILED"
    connection.execute(
        update(agent_actions)
        .where(agent_actions.c.id == action.id)
        .values(
            status=status,
            result_status=result_status,
            result=without_secrets(result),
            body=_scrubbed(action.body),
        )
    )
    _audit(
        connection,
        action="agent.action_confirmed",
        user_id=principal.user_id,
        role_code=None if principal.active_role is None else principal.active_role.role_code,
        action_id=action.id,
        now=now,
        details={
            "tool": action.tool,
            "connection_id": str(action.connection_id),
            "result_status": result_status,
        },
    )
    return get_action(connection, action.id, user_id=principal.user_id, now=now)


def decline_action(
    connection: Connection, principal: Principal, action_id: UUID, *, now: datetime
) -> AgentAction:
    found = get_action(connection, action_id, user_id=principal.user_id, now=now)
    if found.status != "PENDING":
        raise AgentActionError(
            409, "agent_action_decided", "This action was already decided, expired or cancelled."
        )
    connection.execute(
        update(agent_actions)
        .where(agent_actions.c.id == action_id, agent_actions.c.status == "PENDING")
        .values(status="DECLINED", decided_at=now, body=_scrubbed(found.body))
    )
    _audit(
        connection,
        action="agent.action_declined",
        user_id=principal.user_id,
        role_code=None if principal.active_role is None else principal.active_role.role_code,
        action_id=action_id,
        now=now,
        details={"tool": found.tool, "connection_id": str(found.connection_id)},
    )
    return get_action(connection, action_id, user_id=principal.user_id, now=now)
