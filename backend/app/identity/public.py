"""Public interface of the identity module: request principals and authorization.

Other modules depend on these FastAPI dependencies instead of reading sessions or
roles directly. Every protected route must use one of them; hidden frontend
controls are never a substitute.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy import Connection, Engine, Select, func, or_, select

from app.identity.agents import (
    AGENT_REQUEST_SCOPE_KEY,
    AGENT_SCOPES,
    SCOPE_READ,
    SCOPE_WRITE,
    AgentAccess,
    AgentAccessError,
    AgentAuthorization,
    AgentClient,
    AgentCode,
    AgentConnectionLabel,
    AgentConnectionView,
    AgentRefresh,
    AgentRequest,
    IssuedAgentTokens,
    agent_connection_labels,
    agent_principal,
    approve_agent_authorization,
    begin_agent_authorization,
    check_redirect_uri,
    deny_agent_authorization,
    describe_agent_authorization,
    exchange_agent_code,
    get_agent_client,
    list_agent_connections,
    live_agent_connection_owner,
    load_agent_code,
    load_agent_refresh,
    redirect_target,
    register_agent_client,
    revoke_agent_connection,
    revoke_own_agent_connection,
    rotate_agent_refresh,
    verify_agent_access,
)
from app.identity.policy import ROLE_DEFINITIONS, Capability, ScopeGrant, ScopeLevel
from app.identity.service import Principal, csrf_matches, resolve_principal
from app.identity.tables import roles, user_roles, users
from app.system.problems import ApplicationProblem

SESSION_COOKIE = "researchmap_session"
CSRF_HEADER = "X-CSRF-Token"
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

__all__ = [
    "AGENT_REQUEST_SCOPE_KEY",
    "AGENT_SCOPES",
    "SCOPE_READ",
    "SCOPE_WRITE",
    "AgentAccess",
    "AgentAccessError",
    "AgentAuthorization",
    "AgentClient",
    "AgentCode",
    "AgentConnectionLabel",
    "AgentConnectionView",
    "AgentRefresh",
    "AgentRequest",
    "IssuedAgentTokens",
    "agent_connection_labels",
    "approve_agent_authorization",
    "browser_principal",
    "begin_agent_authorization",
    "check_redirect_uri",
    "deny_agent_authorization",
    "describe_agent_authorization",
    "exchange_agent_code",
    "get_agent_client",
    "list_agent_connections",
    "live_agent_connection_owner",
    "load_agent_code",
    "load_agent_refresh",
    "redirect_target",
    "register_agent_client",
    "require_session_principal",
    "role_capabilities",
    "revoke_agent_connection",
    "revoke_own_agent_connection",
    "rotate_agent_refresh",
    "verify_agent_access",
    "CSRF_HEADER",
    "ActiveUser",
    "active_users",
    "active_users_by_email",
    "search_active_users",
    "SESSION_COOKIE",
    "Capability",
    "Principal",
    "ScopeGrant",
    "ScopeLevel",
    "authenticated_principal",
    "database_engine",
    "display_names",
    "require_any_capability",
    "require_capability",
    "require_principal",
    "role_holders",
    "users_named",
    "utc_now",
]


def utc_now() -> datetime:
    return datetime.now(UTC)


def database_engine(request: Request) -> Engine:
    engine: Engine = request.app.state.database_engine
    return engine


def authentication_required() -> ApplicationProblem:
    return ApplicationProblem(401, "authentication_required", "Sign in to continue.")


def authenticated_principal(
    request: Request,
    engine: Annotated[Engine, Depends(database_engine)],
) -> Principal:
    """The signed-in principal, including one who must still change their password."""
    agent_request = request.scope.get(AGENT_REQUEST_SCOPE_KEY)
    if agent_request is not None:
        return _agent_principal(request, engine, agent_request)
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise authentication_required()
    with engine.begin() as connection:
        principal = resolve_principal(connection, token, now=utc_now())
    if principal is None:
        raise authentication_required()
    if request.method not in _SAFE_METHODS and not csrf_matches(
        principal, request.headers.get(CSRF_HEADER)
    ):
        raise ApplicationProblem(403, "csrf_failed", "The request is missing a valid CSRF token.")
    return principal


def _agent_principal(request: Request, engine: Engine, agent_request: object) -> Principal:
    """A connected agent acting for its user (RM-098, ADR-016).

    Only the in-process MCP dispatcher can put an `AgentRequest` in the ASGI scope; HTTP
    clients cannot. It is honoured only for the exact request it was built for, and every
    other rule of the route then applies to the user in the connection's one role. No CSRF
    token is involved: the agent's bearer token never reaches a browser.
    """
    if not isinstance(agent_request, AgentRequest) or (
        request.method,
        request.url.path,
    ) != (agent_request.method, agent_request.path):
        raise ApplicationProblem(403, "agent_request_refused", "This agent request is refused.")
    if (
        request.method not in _SAFE_METHODS
        and not agent_request.writes_allowed
        and not agent_request.human_confirmed
    ):
        raise ApplicationProblem(
            403,
            "agent_read_only",
            "This agent connection may only read. Reconnect to allow writes.",
        )
    with engine.begin() as connection:
        principal = agent_principal(connection, agent_request, now=utc_now())
    if principal is None:
        raise authentication_required()
    return principal


def require_principal(
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> Principal:
    """A signed-in principal allowed to use the workspace."""
    if principal.password_change_required:
        raise ApplicationProblem(
            403,
            "password_change_required",
            "Change your temporary password before continuing.",
        )
    return principal


def role_capabilities(role_code: str) -> frozenset[str]:
    """The capability names a role grants (empty for an unknown role)."""
    role = ROLE_DEFINITIONS.get(role_code)
    return frozenset() if role is None else frozenset(str(item) for item in role.capabilities)


def _not_an_agent(principal: Principal) -> Principal:
    if principal.agent_connection_id is not None:
        raise ApplicationProblem(
            403, "agent_not_allowed", "Only you can do this, in ResearchMAP itself."
        )
    return principal


def browser_principal(
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> Principal:
    """The person in their own browser session, even before a required password change.

    Signing out and changing one's own password are never an agent's (ADR-016).
    """
    return _not_an_agent(principal)


def require_session_principal(
    principal: Annotated[Principal, Depends(require_principal)],
) -> Principal:
    """A person in their own browser session: never a connected agent.

    Consenting to an agent, confirming what an agent prepared, managing connections and
    switching role are for the user only (ADR-016), so these routes refuse agent requests
    outright.
    """
    return _not_an_agent(principal)


def require_capability(capability: Capability) -> Callable[[Principal], Principal]:
    def dependency(
        principal: Annotated[Principal, Depends(require_principal)],
    ) -> Principal:
        if not principal.can(capability):
            raise ApplicationProblem(
                403, "forbidden", "Your active role does not allow this action."
            )
        return principal

    return dependency


def require_any_capability(*capabilities: Capability) -> Callable[[Principal], Principal]:
    """Allow an active role holding at least one of the capabilities."""

    def dependency(
        principal: Annotated[Principal, Depends(require_principal)],
    ) -> Principal:
        if not any(principal.can(capability) for capability in capabilities):
            raise ApplicationProblem(
                403, "forbidden", "Your active role does not allow this action."
            )
        return principal

    return dependency


def display_names(connection: Connection, user_ids: Iterable[UUID]) -> dict[UUID, str]:
    """Display names for users the caller is already entitled to show."""
    wanted = set(user_ids)
    if not wanted:
        return {}
    rows = connection.execute(
        select(users.c.id, users.c.display_name).where(users.c.id.in_(wanted))
    ).all()
    return {row.id: row.display_name for row in rows}


def role_holders(role_code: str, *, now: datetime) -> Select[UUID, UUID | None, UUID | None, str]:
    """Active users whose grant of this role is effective now, one row per grant.

    Columns: ``user_id``, ``faculty_id``, ``department_id`` (the grant's scope)
    and ``display_name``.
    A query builder, so callers keep authorization, search and counts in one query.
    """
    return (
        select(
            user_roles.c.user_id,
            user_roles.c.faculty_id,
            user_roles.c.department_id,
            users.c.display_name,
        )
        .join(roles, roles.c.id == user_roles.c.role_id)
        .join(users, users.c.id == user_roles.c.user_id)
        .where(
            roles.c.code == role_code,
            users.c.status == "active",
            user_roles.c.revoked_at.is_(None),
            user_roles.c.starts_at <= now,
            or_(user_roles.c.ends_at.is_(None), user_roles.c.ends_at > now),
        )
    )


def users_named(fragment: str) -> Select[UUID]:
    """Ids of users whose display name contains ``fragment``, ignoring case (RM-102).

    A query builder, so the caller filters and pages in one query.
    """
    return select(users.c.id).where(users.c.display_name.icontains(fragment, autoescape=True))


@dataclass(frozen=True, slots=True)
class ActiveUser:
    """An existing active account, for historical import reconciliation (RM-082)."""

    id: UUID
    email: str
    display_name: str


def _active(rows: Iterable[Any]) -> list[ActiveUser]:
    return [ActiveUser(row.id, row.email, row.display_name) for row in rows]


def active_users_by_email(connection: Connection, emails: Iterable[str]) -> dict[str, ActiveUser]:
    """Active accounts by lower-cased email. Imports never create accounts."""
    wanted = {email.strip().lower() for email in emails if email.strip()}
    if not wanted:
        return {}
    rows = connection.execute(
        select(users.c.id, users.c.email, users.c.display_name).where(
            func.lower(users.c.email).in_(wanted), users.c.status == "active"
        )
    )
    return {user.email.lower(): user for user in _active(rows)}


def active_users(connection: Connection, user_ids: Iterable[UUID]) -> dict[UUID, ActiveUser]:
    wanted = set(user_ids)
    if not wanted:
        return {}
    rows = connection.execute(
        select(users.c.id, users.c.email, users.c.display_name).where(
            users.c.id.in_(wanted), users.c.status == "active"
        )
    )
    return {user.id: user for user in _active(rows)}


def search_active_users(connection: Connection, query: str, *, limit: int = 20) -> list[ActiveUser]:
    """Active accounts whose name or email contains the query (at least 3 characters).

    For a research administrator matching a historical person to an existing account.
    """
    term = query.strip().lower()
    if len(term) < 3:
        return []
    pattern = "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = connection.execute(
        select(users.c.id, users.c.email, users.c.display_name)
        .where(
            users.c.status == "active",
            or_(
                func.lower(users.c.display_name).like(pattern, escape="\\"),
                func.lower(users.c.email).like(pattern, escape="\\"),
            ),
        )
        .order_by(users.c.display_name, users.c.id)
        .limit(limit)
    )
    return _active(rows)
