"""Browser routes for agent access: consent, connections and confirmations (RM-098).

Every route here needs the person's own session (`require_session_principal`): an agent
can never consent for a user, confirm what it prepared or manage connections. They answer
404 while agent access is off.
"""

import json
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Any, Literal, cast
from uuid import UUID

import anyio
from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine
from starlette.concurrency import run_in_threadpool

from app.agents.actions import (
    AgentAction,
    AgentActionError,
    claim_for_confirmation,
    decline_action,
    finish_confirmed,
    get_action,
    list_actions,
)
from app.agents.dispatch import call_api
from app.agents.settings import AgentAccessSettings
from app.identity.public import (
    SCOPE_WRITE,
    AgentAccessError,
    AgentRequest,
    Principal,
    approve_agent_authorization,
    database_engine,
    deny_agent_authorization,
    describe_agent_authorization,
    list_agent_connections,
    require_session_principal,
    revoke_own_agent_connection,
    utc_now,
)
from app.system.observability import current_correlation_id
from app.system.problems import ApplicationProblem

router = APIRouter()
EngineDependency = Annotated[Engine, Depends(database_engine)]
Person = Annotated[Principal, Depends(require_session_principal)]


def agent_settings(request: Request) -> AgentAccessSettings:
    settings: AgentAccessSettings = request.app.state.agent_access
    if not settings.enabled:
        raise ApplicationProblem(404, "agent_access_disabled", "Agent access is turned off.")
    return settings


Settings = Annotated[AgentAccessSettings, Depends(agent_settings)]


@contextmanager
def _transaction(engine: Engine) -> Generator[Connection]:
    try:
        with engine.begin() as connection:
            yield connection
    except (AgentAccessError, AgentActionError) as error:
        raise ApplicationProblem(error.status, error.code, error.message) from error


class TokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=10, max_length=200)


class ApproveRequest(TokenRequest):
    role_assignment_id: UUID
    allow_write: bool = True


class AuthorizationView(BaseModel):
    client_name: str | None
    redirect_target: str
    requested_write: bool
    expires_at: datetime


class RedirectView(BaseModel):
    redirect_to: str


ConnectionStatus = Literal["active", "role_ended", "expired"]
ActionStatus = Literal[
    "pending", "running", "completed", "failed", "declined", "expired", "cancelled", "interrupted"
]


class ConnectionView(BaseModel):
    id: UUID
    client_name: str | None
    redirect_target: str
    role_code: str
    role_name: str
    can_write: bool
    created_at: datetime
    last_used_at: datetime | None
    status: ConnectionStatus


class ConnectionList(BaseModel):
    items: list[ConnectionView]


class ActionView(BaseModel):
    id: UUID
    connection_id: UUID
    client_name: str | None
    role_code: str
    role_name: str
    tool: str
    description: str
    method: str
    path: str
    query: list[list[str]]
    values: Any
    status: ActionStatus
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None
    # Confirmed but still running after the run lease: the server stopped mid-run.
    stalled: bool
    attempts: int
    can_confirm: bool
    can_decline: bool
    result_status: int | None
    result: Any


class ActionList(BaseModel):
    items: list[ActionView]


def _action_view(action: AgentAction) -> ActionView:
    return ActionView(
        id=action.id,
        connection_id=action.connection_id,
        client_name=action.client_name,
        role_code=action.role_code,
        role_name=action.role_name,
        tool=action.tool,
        description=action.description,
        method=action.method,
        path=action.path,
        query=action.query,
        values=action.shown_body,
        status=cast(ActionStatus, action.status.lower()),
        created_at=action.created_at,
        expires_at=action.expires_at,
        decided_at=action.decided_at,
        stalled=action.stalled,
        attempts=action.attempts,
        can_confirm=action.can_confirm,
        can_decline=action.can_decline,
        result_status=action.result_status,
        result=action.result,
    )


@router.post("/agent-authorizations/lookup", response_model=AuthorizationView)
def lookup_route(
    body: TokenRequest, person: Person, engine: EngineDependency, settings: Settings
) -> AuthorizationView:
    """What an agent asks for, for the consent screen."""
    with _transaction(engine) as connection:
        found = describe_agent_authorization(connection, body.token, now=utc_now())
    return AuthorizationView(
        client_name=found.client_name,
        redirect_target=found.redirect_target,
        requested_write=SCOPE_WRITE in found.scopes,
        expires_at=found.expires_at,
    )


@router.post("/agent-authorizations/approve", response_model=RedirectView)
def approve_route(
    body: ApproveRequest, person: Person, engine: EngineDependency, settings: Settings
) -> RedirectView:
    """The user allows the agent, in one of their roles; the browser returns to the agent."""
    with _transaction(engine) as connection:
        target = approve_agent_authorization(
            connection,
            person,
            body.token,
            role_assignment_id=body.role_assignment_id,
            allow_write=body.allow_write,
            now=utc_now(),
        )
    return RedirectView(redirect_to=target)


@router.post("/agent-authorizations/deny", response_model=RedirectView)
def deny_route(
    body: TokenRequest, person: Person, engine: EngineDependency, settings: Settings
) -> RedirectView:
    with _transaction(engine) as connection:
        target = deny_agent_authorization(connection, person, body.token, now=utc_now())
    return RedirectView(redirect_to=target)


@router.get("/agent-connections", response_model=ConnectionList)
def connections_route(
    person: Person, engine: EngineDependency, settings: Settings
) -> ConnectionList:
    with _transaction(engine) as connection:
        found = list_agent_connections(connection, person.user_id, now=utc_now())
    return ConnectionList(
        items=[
            ConnectionView(
                id=item.id,
                client_name=item.client_name,
                redirect_target=item.redirect_target,
                role_code=item.role_code,
                role_name=item.role_name,
                can_write=SCOPE_WRITE in item.scopes,
                created_at=item.created_at,
                last_used_at=item.last_used_at,
                status=cast(ConnectionStatus, item.status),
            )
            for item in found
        ]
    )


@router.delete("/agent-connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_route(
    connection_id: UUID, person: Person, engine: EngineDependency, settings: Settings
) -> Response:
    """Revoke at once: the agent's next request is refused."""
    with _transaction(engine) as connection:
        revoke_own_agent_connection(connection, person, connection_id, now=utc_now())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/agent-actions", response_model=ActionList)
def actions_route(
    person: Person,
    engine: EngineDependency,
    settings: Settings,
    pending: bool = True,
) -> ActionList:
    with _transaction(engine) as connection:
        found = list_actions(connection, person.user_id, pending_only=pending, now=utc_now())
    return ActionList(items=[_action_view(item) for item in found])


@router.get("/agent-actions/{action_id}", response_model=ActionView)
def action_route(
    action_id: UUID, person: Person, engine: EngineDependency, settings: Settings
) -> ActionView:
    with _transaction(engine) as connection:
        found = get_action(connection, action_id, user_id=person.user_id, now=utc_now())
    return _action_view(found)


@router.post("/agent-actions/{action_id}/confirm", response_model=ActionView)
async def confirm_route(
    action_id: UUID,
    person: Person,
    engine: EngineDependency,
    settings: Settings,
    request: Request,
) -> ActionView:
    """The user's final click: the prepared request runs now, as them, in the agent's role.

    The confirmation is recorded before the run, and the run and its result are shielded
    from cancellation, so a closed browser can't lose them. If the server stops mid-run, the
    action stays running until the run lease passes; the user can then confirm again, which
    sends the same request with the same idempotency key.
    """

    def claim() -> AgentAction:
        with _transaction(engine) as connection:
            return claim_for_confirmation(connection, person, action_id, now=utc_now())

    action = await run_in_threadpool(claim)
    headers = {"accept": "application/json", "idempotency-key": action.idempotency_key}
    body = b""
    if action.body is not None:
        body = json.dumps(action.body).encode()
        headers["content-type"] = "application/json"
    request_id = current_correlation_id()
    if request_id:
        headers["x-request-id"] = request_id
    finished: AgentAction | None = None
    with anyio.CancelScope(shield=True):
        response = await call_api(
            request.app,
            AgentRequest(
                connection_id=action.connection_id,
                method=action.method,
                path=action.path,
                human_confirmed=True,
            ),
            query=[(pair[0], pair[1]) for pair in action.query],
            headers=headers,
            body=body,
        )
        result: Any = response.json() if response.is_json else None

        def finish() -> AgentAction:
            with _transaction(engine) as connection:
                return finish_confirmed(
                    connection,
                    person,
                    action,
                    result_status=response.status,
                    result=result,
                    now=utc_now(),
                )

        finished = await run_in_threadpool(finish)
    # Only a cancelled scope ends early, and nothing cancels a shielded one.
    assert finished is not None
    return _action_view(finished)


@router.post("/agent-actions/{action_id}/decline", response_model=ActionView)
def decline_route(
    action_id: UUID, person: Person, engine: EngineDependency, settings: Settings
) -> ActionView:
    with _transaction(engine) as connection:
        found = decline_action(connection, person, action_id, now=utc_now())
    return _action_view(found)
