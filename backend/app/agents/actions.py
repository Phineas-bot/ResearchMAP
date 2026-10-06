"""Decisions an agent prepares, which run only when the user confirms them (ADR-016).

An agent may reach every academic, publication and authorization decision its user's role
can make, but it never makes one: the tool stores the exact request and returns a link.
The user opens it in ResearchMAP, signed in, and confirms or declines that exact action.
Confirming is the final click: the request then runs at once as the user, in the
connection's role. Unconfirmed actions expire after a day, and revoking the connection
cancels them.

Confirming is recorded before the request runs. If the server stops mid-run, the action
stays running; once that has lasted longer than RUN_LEASE, the user can confirm again,
which sends the same request with the same idempotency key. The API never applies one
request twice: keyed routes answer with the result they recorded, and the others refuse
what has already happened.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, and_, select, update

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
# A confirmed request runs at once, in well under a minute. One still running after this
# long was interrupted: the server stopped before it could record the result.
RUN_LEASE = timedelta(minutes=5)
# What still needs the user: pending actions, and confirmed ones running or interrupted.
_OPEN = ("PENDING", "RUNNING")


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
    run_started_at: datetime | None
    attempts: int
    # Confirmed, but still running after RUN_LEASE: the server stopped mid-run.
    stalled: bool
    result_status: int | None
    result: Any

    @property
    def shown_body(self) -> Any:
        """The values as the user sees them: secrets hidden."""
        return without_secrets(self.body)

    @property
    def can_confirm(self) -> bool:
        """Pending, or interrupted mid-run, when confirming sends the same request again."""
        return self.status == "PENDING" or self.stalled

    @property
    def can_decline(self) -> bool:
        return self.status == "PENDING"


def _not_found() -> AgentActionError:
    return AgentActionError(404, "not_found", "Resource not found.")


def _running() -> AgentActionError:
    return AgentActionError(
        409, "agent_action_running", "This action is running now. Check again in a moment."
    )


def _scrubbed(body: Any) -> Any:
    """The body without secret values, kept for the record once the action is decided."""
    if isinstance(body, dict):
        return {key: _scrubbed(value) for key, value in body.items() if key not in SECRET_FIELDS}
    if isinstance(body, list):
        return [_scrubbed(item) for item in body]
    return body


def _stalled(row: Any, now: datetime) -> bool:
    started = row["run_started_at"]
    return row["status"] == "RUNNING" and started is not None and started + RUN_LEASE <= now


def _row_to_action(row: Any, label: AgentConnectionLabel | None, now: datetime) -> AgentAction:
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
        run_started_at=row["run_started_at"],
        attempts=row["attempts"],
        stalled=_stalled(row, now),
        result_status=row["result_status"],
        result=row["result"],
    )


def _select() -> Any:
    return select(agent_actions)


def _actions(connection: Connection, rows: list[Any], *, now: datetime) -> list[AgentAction]:
    labels = agent_connection_labels(connection, [row["connection_id"] for row in rows])
    return [_row_to_action(row, labels.get(row["connection_id"]), now) for row in rows]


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


def _role(principal: Principal) -> str | None:
    return None if principal.active_role is None else principal.active_role.role_code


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


def _live(connection: Connection, row: Any, *, now: datetime) -> bool:
    return live_agent_connection_owner(connection, row["connection_id"], now=now) == row["user_id"]


def _settle(connection: Connection, row: Any, *, now: datetime) -> Any:
    """Close an action that can no longer run; returns the fresh row.

    A pending action expires after a day and is cancelled when its connection ends. An
    interrupted run can be run again while its connection lives. Once the connection has
    ended, its outcome can't be learned here, so it is recorded as interrupted.
    """
    values: dict[str, Any]
    if row["status"] == "PENDING":
        if row["expires_at"] <= now:
            values = {"status": "EXPIRED", "decided_at": now}
        elif not _live(connection, row, now=now):
            values = {"status": "CANCELLED", "decided_at": now}
        else:
            return row
    elif _stalled(row, now) and not _live(connection, row, now=now):
        values = {"status": "INTERRUPTED"}
    else:
        return row
    connection.execute(
        update(agent_actions)
        .where(agent_actions.c.id == row["id"], agent_actions.c.status == row["status"])
        .values(**values, body=_scrubbed(row["body"]))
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
    return _actions(connection, [_settle(connection, row, now=now)], now=now)[0]


def list_actions(
    connection: Connection, user_id: UUID, *, pending_only: bool, now: datetime
) -> list[AgentAction]:
    """The user's actions, newest first; `pending_only` keeps those that still need them."""
    statement = _select().where(agent_actions.c.user_id == user_id)
    if pending_only:
        statement = statement.where(agent_actions.c.status.in_(_OPEN))
    rows = connection.execute(
        statement.order_by(agent_actions.c.created_at.desc(), agent_actions.c.id).limit(200)
    ).mappings()
    settled = [_settle(connection, row, now=now) for row in list(rows)]
    actions = _actions(connection, settled, now=now)
    if pending_only:
        actions = [item for item in actions if item.status in _OPEN]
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
    return _actions(connection, [_settle(connection, row, now=now)], now=now)[0]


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
    """The user confirms: record it, and mark the action running so one run goes at a time.

    A pending action starts its first run. An interrupted one (see RUN_LEASE) starts
    another run of the same request; any other state refuses.
    """
    found = get_action(connection, action_id, user_id=principal.user_id, now=now)
    if found.status == "RUNNING" and not found.stalled:
        raise _running()
    if not found.can_confirm:
        raise AgentActionError(
            409, "agent_action_decided", "This action was already decided, expired or cancelled."
        )
    unclaimed = (
        agent_actions.c.status == "PENDING"
        if found.status == "PENDING"
        else and_(
            agent_actions.c.status == "RUNNING",
            agent_actions.c.run_started_at == found.run_started_at,
        )
    )
    claimed = connection.execute(
        update(agent_actions)
        .where(agent_actions.c.id == action_id, unclaimed)
        .values(
            status="RUNNING",
            decided_at=found.decided_at or now,
            run_started_at=now,
            attempts=agent_actions.c.attempts + 1,
        )
    ).rowcount
    if claimed != 1:
        raise _running()
    _audit(
        connection,
        action="agent.action_confirmed",
        user_id=principal.user_id,
        role_code=_role(principal),
        action_id=action_id,
        now=now,
        details={
            "tool": found.tool,
            "connection_id": str(found.connection_id),
            "attempt": found.attempts + 1,
        },
    )
    return get_action(connection, action_id, user_id=principal.user_id, now=now)


def finish_confirmed(
    connection: Connection,
    principal: Principal,
    action: AgentAction,
    *,
    result_status: int,
    result: Any,
    now: datetime,
) -> AgentAction:
    """Record what the confirmed request did; the first run to finish records its result."""
    status = "COMPLETED" if result_status < 400 else "FAILED"
    finished = connection.execute(
        update(agent_actions)
        .where(agent_actions.c.id == action.id, agent_actions.c.status == "RUNNING")
        .values(
            status=status,
            result_status=result_status,
            result=without_secrets(result),
            body=_scrubbed(action.body),
        )
    ).rowcount
    if finished:
        _audit(
            connection,
            action="agent.action_finished",
            user_id=principal.user_id,
            role_code=_role(principal),
            action_id=action.id,
            now=now,
            details={
                "tool": action.tool,
                "connection_id": str(action.connection_id),
                "attempt": action.attempts,
                "result_status": result_status,
            },
        )
    return get_action(connection, action.id, user_id=principal.user_id, now=now)


def decline_action(
    connection: Connection, principal: Principal, action_id: UUID, *, now: datetime
) -> AgentAction:
    found = get_action(connection, action_id, user_id=principal.user_id, now=now)
    if not found.can_decline:
        raise AgentActionError(
            409,
            "agent_action_decided",
            "This action was already confirmed, decided, expired or cancelled.",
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
        role_code=_role(principal),
        action_id=action_id,
        now=now,
        details={"tool": found.tool, "connection_id": str(found.connection_id)},
    )
    return get_action(connection, action_id, user_id=principal.user_id, now=now)
