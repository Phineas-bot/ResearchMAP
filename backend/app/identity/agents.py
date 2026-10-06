"""Agent access: the OAuth side of user-directed agents (RM-098, ADR-016).

A user connects an AI agent of their choice through the MCP server. ResearchMAP is the
authorization server:

- Clients register themselves (dynamic client registration) as public clients: PKCE
  protects the code exchange, so no client secret is stored.
- The user signs in and consents on a ResearchMAP screen, choosing one of their roles
  (decision D1) and whether the agent may write.
- A connection binds the user, that role, the client and the granted scopes. It holds
  short-lived access tokens and rotating refresh tokens (decision D5).
- Every secret (consent links, codes, tokens) is stored only as a SHA-256 hash and never
  logged. Revoking a connection stops its tokens at the next request.

The agent then acts only as that user in that role: `agent_principal` builds the same
`Principal` a session would, and every API rule applies unchanged.
"""

import hashlib
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit
from uuid import UUID, uuid4

from sqlalchemy import Connection, select, update

from app.governance_audit.public import record_audit
from app.identity.service import Principal, RoleAssignment, valid_assignments
from app.identity.tables import (
    agent_authorization_codes,
    agent_authorization_requests,
    agent_clients,
    agent_connections,
    agent_tokens,
    roles,
    user_roles,
    users,
)

SCOPE_READ = "researchmap.read"
SCOPE_WRITE = "researchmap.write"
AGENT_SCOPES = (SCOPE_READ, SCOPE_WRITE)

CONSENT_TTL = timedelta(minutes=10)
CODE_TTL = timedelta(minutes=5)
ACCESS_TTL = timedelta(hours=1)
REFRESH_TTL = timedelta(days=30)
LAST_USED_INTERVAL = timedelta(minutes=1)

# Recognisable prefixes, so a leaked token can be found by secret scanners.
_ACCESS_PREFIX = "rma_"
_REFRESH_PREFIX = "rmr_"
_CODE_PREFIX = "rmc_"
_CONSENT_PREFIX = "rmq_"

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})
# Schemes that must never receive an authorization code.
_FORBIDDEN_SCHEMES = frozenset(
    {"javascript", "data", "file", "vbscript", "about", "blob", "ftp", "ws", "wss", "mailto"}
)


class AgentAccessError(Exception):
    """A refused agent-access step. `code` is stable for the API and tests."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class AgentClient:
    client_id: str
    client_name: str | None
    redirect_uris: tuple[str, ...]
    registration: dict[str, Any]


@dataclass(frozen=True, slots=True)
class AgentAuthorization:
    """A consent waiting for the user: what the client asked for."""

    id: UUID
    client_id: str
    client_name: str | None
    redirect_uri: str
    redirect_uri_provided_explicitly: bool
    code_challenge: str
    scopes: tuple[str, ...]
    resource: str | None
    state: str | None
    expires_at: datetime

    @property
    def redirect_target(self) -> str:
        """Where the approval is sent, as the consent screen shows it."""
        return redirect_target(self.redirect_uri)


@dataclass(frozen=True, slots=True)
class AgentCode:
    id: UUID
    client_id: str
    user_id: UUID
    role_assignment_id: UUID
    scopes: tuple[str, ...]
    code_challenge: str
    redirect_uri: str
    redirect_uri_provided_explicitly: bool
    resource: str | None
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class AgentRefresh:
    id: UUID
    connection_id: UUID
    client_id: str
    user_id: UUID
    scopes: tuple[str, ...]
    resource: str | None
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class AgentAccess:
    """A verified access token: who the agent acts for, and what it may do."""

    token_id: UUID
    connection_id: UUID
    client_id: str
    user_id: UUID
    role_assignment_id: UUID
    role_code: str
    scopes: tuple[str, ...]
    resource: str | None
    expires_at: datetime

    @property
    def can_write(self) -> bool:
        return SCOPE_WRITE in self.scopes


@dataclass(frozen=True, slots=True)
class IssuedAgentTokens:
    access_token: str
    refresh_token: str
    expires_in: int
    scopes: tuple[str, ...]
    connection_id: UUID


@dataclass(frozen=True, slots=True)
class AgentConnectionView:
    id: UUID
    client_id: str
    client_name: str | None
    redirect_target: str
    role: RoleAssignment | None
    role_code: str
    role_name: str
    scopes: tuple[str, ...]
    created_at: datetime
    last_used_at: datetime | None
    status: str  # active | role_ended | expired


@dataclass(frozen=True, slots=True)
class AgentRequest:
    """The identity an in-process API call carries for an agent (ADR-016).

    The MCP dispatcher puts it in the ASGI scope under `AGENT_REQUEST_SCOPE_KEY`, which no
    HTTP client can set. It is valid only for the one request the dispatcher built: this
    `method` on this concrete `path`. `human_confirmed` is set only when the user confirmed
    a prepared action in ResearchMAP.
    """

    connection_id: UUID
    method: str
    path: str
    # The connection holds the write scope; without it only safe methods pass.
    writes_allowed: bool = False
    human_confirmed: bool = False


AGENT_REQUEST_SCOPE_KEY = "researchmap.agent_request"


def _new_token(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(32)


def _token_hash(token: str) -> str:
    """Secrets are stored and looked up only as their SHA-256 hash."""
    return hashlib.sha256(token.encode()).hexdigest()


def _audit(
    connection: Connection,
    *,
    action: str,
    actor_user_id: UUID | None,
    actor_role: str | None,
    connection_id: UUID | None,
    now: datetime,
    details: dict[str, Any],
) -> None:
    record_audit(
        connection,
        action=action,
        resource_type="agent_connection",
        resource_id=connection_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        occurred_at=now,
        details=details,
    )


def redirect_target(uri: str) -> str:
    """The scheme and host an approval goes to, without path or query."""
    parts = urlsplit(uri)
    if parts.scheme in {"http", "https"}:
        return f"{parts.scheme}://{parts.netloc}"
    return f"{parts.scheme}:"


def check_redirect_uri(uri: str) -> None:
    """Accept https anywhere, http only on this computer, and private-use app schemes."""
    parts = urlsplit(uri)
    scheme = parts.scheme.lower()
    if parts.fragment:
        raise AgentAccessError(400, "invalid_redirect_uri", "A redirect address can't have a #.")
    if scheme == "https":
        if not parts.hostname:
            raise AgentAccessError(400, "invalid_redirect_uri", "The redirect needs a host.")
        return
    if scheme == "http":
        if (parts.hostname or "").lower() not in _LOOPBACK_HOSTS:
            raise AgentAccessError(
                400,
                "invalid_redirect_uri",
                "Plain http redirects are allowed only to this computer (localhost).",
            )
        return
    if not scheme or scheme in _FORBIDDEN_SCHEMES:
        raise AgentAccessError(400, "invalid_redirect_uri", "This redirect scheme isn't allowed.")


def register_agent_client(
    connection: Connection,
    *,
    client_id: str,
    client_name: str | None,
    redirect_uris: Sequence[str],
    registration: dict[str, Any],
    now: datetime,
) -> None:
    if not redirect_uris:
        raise AgentAccessError(400, "invalid_redirect_uri", "At least one redirect is required.")
    for uri in redirect_uris:
        check_redirect_uri(uri)
    name = None if client_name is None else " ".join(client_name.split())[:200] or None
    connection.execute(
        agent_clients.insert().values(
            client_id=client_id,
            client_name=name,
            redirect_uris=list(redirect_uris),
            registration=registration,
            created_at=now,
        )
    )
    _audit(
        connection,
        action="agent.client_registered",
        actor_user_id=None,
        actor_role=None,
        connection_id=None,
        now=now,
        details={"client_id": client_id, "client_name": name},
    )


def get_agent_client(connection: Connection, client_id: str) -> AgentClient | None:
    row = (
        connection.execute(select(agent_clients).where(agent_clients.c.client_id == client_id))
        .mappings()
        .first()
    )
    if row is None:
        return None
    return AgentClient(
        client_id=row["client_id"],
        client_name=row["client_name"],
        redirect_uris=tuple(row["redirect_uris"]),
        registration=dict(row["registration"]),
    )


def _scopes(values: Sequence[str] | None) -> tuple[str, ...]:
    """The known scopes, in a stable order; reading is always included."""
    wanted = set(values or AGENT_SCOPES)
    unknown = wanted - set(AGENT_SCOPES)
    if unknown:
        raise AgentAccessError(
            400, "invalid_scope", "Unknown scopes: " + ", ".join(sorted(unknown))
        )
    return tuple(scope for scope in AGENT_SCOPES if scope in wanted or scope == SCOPE_READ)


def begin_agent_authorization(
    connection: Connection,
    *,
    client_id: str,
    redirect_uri: str,
    redirect_uri_provided_explicitly: bool,
    code_challenge: str,
    scopes: Sequence[str] | None,
    resource: str | None,
    state: str | None,
    now: datetime,
) -> str:
    """Record what the client asks for; returns the consent token for the screen's link."""
    token = _new_token(_CONSENT_PREFIX)
    connection.execute(
        agent_authorization_requests.insert().values(
            id=uuid4(),
            token_hash=_token_hash(token),
            client_id=client_id,
            redirect_uri=redirect_uri,
            redirect_uri_provided_explicitly=redirect_uri_provided_explicitly,
            code_challenge=code_challenge,
            scopes=list(_scopes(scopes)),
            resource=resource,
            state=state,
            created_at=now,
            expires_at=now + CONSENT_TTL,
        )
    )
    return token


def _pending_authorization(
    connection: Connection, token: str, *, now: datetime, lock: bool = False
) -> AgentAuthorization | None:
    statement = (
        select(agent_authorization_requests, agent_clients.c.client_name)
        .join(
            agent_clients,
            agent_clients.c.client_id == agent_authorization_requests.c.client_id,
        )
        .where(
            agent_authorization_requests.c.token_hash == _token_hash(token),
            agent_authorization_requests.c.completed_at.is_(None),
            agent_authorization_requests.c.expires_at > now,
        )
    )
    if lock:
        statement = statement.with_for_update(of=agent_authorization_requests)
    row = connection.execute(statement).mappings().first()
    if row is None:
        return None
    return AgentAuthorization(
        id=row["id"],
        client_id=row["client_id"],
        client_name=row["client_name"],
        redirect_uri=row["redirect_uri"],
        redirect_uri_provided_explicitly=row["redirect_uri_provided_explicitly"],
        code_challenge=row["code_challenge"],
        scopes=tuple(row["scopes"]),
        resource=row["resource"],
        state=row["state"],
        expires_at=row["expires_at"],
    )


def _authorization_gone() -> AgentAccessError:
    return AgentAccessError(
        404,
        "agent_authorization_not_found",
        "This connection request has expired or was already answered. Start again from your agent.",
    )


def describe_agent_authorization(
    connection: Connection, token: str, *, now: datetime
) -> AgentAuthorization:
    found = _pending_authorization(connection, token, now=now)
    if found is None:
        raise _authorization_gone()
    return found


def _with_query(uri: str, **params: str | None) -> str:
    parts = urlsplit(uri)
    extra = urlencode({key: value for key, value in params.items() if value is not None})
    query = f"{parts.query}&{extra}" if parts.query else extra
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))


def _role_code(principal: Principal) -> str | None:
    return None if principal.active_role is None else principal.active_role.role_code


def approve_agent_authorization(
    connection: Connection,
    principal: Principal,
    token: str,
    *,
    role_assignment_id: UUID,
    allow_write: bool,
    now: datetime,
) -> str:
    """The user allows the agent: issue a single-use code; returns the client redirect."""
    request = _pending_authorization(connection, token, now=now, lock=True)
    if request is None:
        raise _authorization_gone()
    role = next(
        (
            item
            for item in valid_assignments(connection, principal.user_id, now=now)
            if item.id == role_assignment_id
        ),
        None,
    )
    if role is None:
        raise AgentAccessError(
            422, "invalid_role", "Choose one of your current roles for the agent to act in."
        )
    scopes = [SCOPE_READ] + ([SCOPE_WRITE] if allow_write and SCOPE_WRITE in request.scopes else [])
    code = _new_token(_CODE_PREFIX)
    connection.execute(
        agent_authorization_codes.insert().values(
            id=uuid4(),
            code_hash=_token_hash(code),
            client_id=request.client_id,
            user_id=principal.user_id,
            role_assignment_id=role.id,
            scopes=scopes,
            code_challenge=request.code_challenge,
            redirect_uri=request.redirect_uri,
            redirect_uri_provided_explicitly=request.redirect_uri_provided_explicitly,
            resource=request.resource,
            created_at=now,
            expires_at=now + CODE_TTL,
        )
    )
    connection.execute(
        update(agent_authorization_requests)
        .where(agent_authorization_requests.c.id == request.id)
        .values(completed_at=now)
    )
    _audit(
        connection,
        action="agent.authorized",
        actor_user_id=principal.user_id,
        actor_role=_role_code(principal),
        connection_id=None,
        now=now,
        details={
            "client_id": request.client_id,
            "client_name": request.client_name,
            "acting_role": role.role_code,
            "scopes": scopes,
            "redirect_target": request.redirect_target,
        },
    )
    return _with_query(request.redirect_uri, code=code, state=request.state)


def deny_agent_authorization(
    connection: Connection, principal: Principal, token: str, *, now: datetime
) -> str:
    request = _pending_authorization(connection, token, now=now, lock=True)
    if request is None:
        raise _authorization_gone()
    connection.execute(
        update(agent_authorization_requests)
        .where(agent_authorization_requests.c.id == request.id)
        .values(completed_at=now)
    )
    _audit(
        connection,
        action="agent.authorization_denied",
        actor_user_id=principal.user_id,
        actor_role=_role_code(principal),
        connection_id=None,
        now=now,
        details={"client_id": request.client_id, "client_name": request.client_name},
    )
    return _with_query(
        request.redirect_uri,
        error="access_denied",
        error_description="The user did not allow this agent.",
        state=request.state,
    )


def load_agent_code(
    connection: Connection, client_id: str, code: str, *, now: datetime
) -> AgentCode | None:
    """An unused, unexpired code of this client. A replayed code revokes what it created."""
    row = (
        connection.execute(
            select(agent_authorization_codes).where(
                agent_authorization_codes.c.code_hash == _token_hash(code),
                agent_authorization_codes.c.client_id == client_id,
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    if row["used_at"] is not None:
        if row["connection_id"] is not None:
            revoke_agent_connection(
                connection, row["connection_id"], reason="code_replay", actor=None, now=now
            )
        return None
    if row["expires_at"] <= now:
        return None
    return AgentCode(
        id=row["id"],
        client_id=row["client_id"],
        user_id=row["user_id"],
        role_assignment_id=row["role_assignment_id"],
        scopes=tuple(row["scopes"]),
        code_challenge=row["code_challenge"],
        redirect_uri=row["redirect_uri"],
        redirect_uri_provided_explicitly=row["redirect_uri_provided_explicitly"],
        resource=row["resource"],
        expires_at=row["expires_at"],
    )


def _issue_tokens(
    connection: Connection,
    *,
    connection_id: UUID,
    scopes: Sequence[str],
    resource: str | None,
    now: datetime,
) -> IssuedAgentTokens:
    access = _new_token(_ACCESS_PREFIX)
    refresh = _new_token(_REFRESH_PREFIX)
    for kind, value, ttl in (("access", access, ACCESS_TTL), ("refresh", refresh, REFRESH_TTL)):
        connection.execute(
            agent_tokens.insert().values(
                id=uuid4(),
                connection_id=connection_id,
                kind=kind,
                token_hash=_token_hash(value),
                scopes=list(scopes),
                resource=resource,
                created_at=now,
                expires_at=now + ttl,
            )
        )
    return IssuedAgentTokens(
        access_token=access,
        refresh_token=refresh,
        expires_in=int(ACCESS_TTL.total_seconds()),
        scopes=tuple(scopes),
        connection_id=connection_id,
    )


def exchange_agent_code(
    connection: Connection, code: AgentCode, *, resource: str, now: datetime
) -> IssuedAgentTokens:
    """Create the connection and its first tokens. The code works once."""
    claimed = connection.execute(
        update(agent_authorization_codes)
        .where(
            agent_authorization_codes.c.id == code.id,
            agent_authorization_codes.c.used_at.is_(None),
        )
        .values(used_at=now)
    ).rowcount
    if claimed != 1:
        raise AgentAccessError(400, "invalid_grant", "This authorization code was already used.")
    connection_id = uuid4()
    connection.execute(
        agent_connections.insert().values(
            id=connection_id,
            user_id=code.user_id,
            role_assignment_id=code.role_assignment_id,
            client_id=code.client_id,
            scopes=list(code.scopes),
            created_at=now,
        )
    )
    connection.execute(
        update(agent_authorization_codes)
        .where(agent_authorization_codes.c.id == code.id)
        .values(connection_id=connection_id)
    )
    issued = _issue_tokens(
        connection,
        connection_id=connection_id,
        scopes=code.scopes,
        resource=code.resource or resource,
        now=now,
    )
    client = get_agent_client(connection, code.client_id)
    role = next(
        (
            item
            for item in valid_assignments(connection, code.user_id, now=now)
            if item.id == code.role_assignment_id
        ),
        None,
    )
    _audit(
        connection,
        action="agent.connected",
        actor_user_id=code.user_id,
        actor_role=None if role is None else role.role_code,
        connection_id=connection_id,
        now=now,
        details={
            "client_id": code.client_id,
            "client_name": None if client is None else client.client_name,
            "scopes": list(code.scopes),
        },
    )
    return issued


def _live_connection(connection: Connection, connection_id: UUID) -> Any:
    return (
        connection.execute(
            select(agent_connections).where(
                agent_connections.c.id == connection_id,
                agent_connections.c.revoked_at.is_(None),
            )
        )
        .mappings()
        .first()
    )


def load_agent_refresh(
    connection: Connection, client_id: str, token: str, *, now: datetime
) -> AgentRefresh | None:
    """A current refresh token of this client. Reusing a replaced one revokes the connection."""
    row = (
        connection.execute(
            select(agent_tokens, agent_connections.c.client_id, agent_connections.c.user_id)
            .join(agent_connections, agent_connections.c.id == agent_tokens.c.connection_id)
            .where(
                agent_tokens.c.token_hash == _token_hash(token),
                agent_tokens.c.kind == "refresh",
            )
        )
        .mappings()
        .first()
    )
    if row is None or row["client_id"] != client_id:
        return None
    if row["rotated_at"] is not None:
        # Decision D5: a replaced refresh token presented again means it leaked.
        revoke_agent_connection(
            connection, row["connection_id"], reason="refresh_reuse", actor=None, now=now
        )
        return None
    if row["expires_at"] <= now or _live_connection(connection, row["connection_id"]) is None:
        return None
    return AgentRefresh(
        id=row["id"],
        connection_id=row["connection_id"],
        client_id=row["client_id"],
        user_id=row["user_id"],
        scopes=tuple(row["scopes"]),
        resource=row["resource"],
        expires_at=row["expires_at"],
    )


def rotate_agent_refresh(
    connection: Connection,
    refresh: AgentRefresh,
    *,
    scopes: Sequence[str] | None,
    now: datetime,
) -> IssuedAgentTokens:
    """Replace a refresh token and its access token; scopes may only narrow."""
    claimed = connection.execute(
        update(agent_tokens)
        .where(agent_tokens.c.id == refresh.id, agent_tokens.c.rotated_at.is_(None))
        .values(rotated_at=now)
    ).rowcount
    if claimed != 1:
        raise AgentAccessError(400, "invalid_grant", "This refresh token was already used.")
    granted = tuple(scope for scope in refresh.scopes if not scopes or scope in scopes)
    if SCOPE_READ not in granted:
        granted = (SCOPE_READ, *granted)
    return _issue_tokens(
        connection,
        connection_id=refresh.connection_id,
        scopes=granted,
        resource=refresh.resource,
        now=now,
    )


def _valid_role(
    connection: Connection, user_id: UUID, role_assignment_id: UUID, *, now: datetime
) -> RoleAssignment | None:
    return next(
        (
            item
            for item in valid_assignments(connection, user_id, now=now)
            if item.id == role_assignment_id
        ),
        None,
    )


def verify_agent_access(connection: Connection, token: str, *, now: datetime) -> AgentAccess | None:
    """A live access token whose connection, user and role are all still valid."""
    row = (
        connection.execute(
            select(
                agent_tokens.c.id,
                agent_tokens.c.scopes,
                agent_tokens.c.resource,
                agent_tokens.c.expires_at,
                agent_connections.c.id.label("connection_id"),
                agent_connections.c.client_id,
                agent_connections.c.user_id,
                agent_connections.c.role_assignment_id,
                agent_connections.c.last_used_at,
            )
            .join(agent_connections, agent_connections.c.id == agent_tokens.c.connection_id)
            .join(users, users.c.id == agent_connections.c.user_id)
            .where(
                agent_tokens.c.token_hash == _token_hash(token),
                agent_tokens.c.kind == "access",
                agent_tokens.c.expires_at > now,
                agent_connections.c.revoked_at.is_(None),
                users.c.status == "active",
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    role = _valid_role(connection, row["user_id"], row["role_assignment_id"], now=now)
    if role is None:
        return None
    if row["last_used_at"] is None or now - row["last_used_at"] >= LAST_USED_INTERVAL:
        connection.execute(
            update(agent_connections)
            .where(agent_connections.c.id == row["connection_id"])
            .values(last_used_at=now)
        )
    return AgentAccess(
        token_id=row["id"],
        connection_id=row["connection_id"],
        client_id=row["client_id"],
        user_id=row["user_id"],
        role_assignment_id=row["role_assignment_id"],
        role_code=role.role_code,
        scopes=tuple(row["scopes"]),
        resource=row["resource"],
        expires_at=row["expires_at"],
    )


def live_agent_connection_owner(
    connection: Connection, connection_id: UUID, *, now: datetime
) -> UUID | None:
    """The user a live connection acts for: not revoked, user active, role still valid."""
    row = connection.execute(
        select(agent_connections.c.user_id, agent_connections.c.role_assignment_id)
        .join(users, users.c.id == agent_connections.c.user_id)
        .where(
            agent_connections.c.id == connection_id,
            agent_connections.c.revoked_at.is_(None),
            users.c.status == "active",
        )
    ).first()
    if row is None:
        return None
    if _valid_role(connection, row.user_id, row.role_assignment_id, now=now) is None:
        return None
    return row.user_id


def agent_principal(
    connection: Connection, request: AgentRequest, *, now: datetime
) -> Principal | None:
    """The principal an agent request acts as: the user, in the connection's one role."""
    row = (
        connection.execute(
            select(
                agent_connections.c.user_id,
                agent_connections.c.role_assignment_id,
                users.c.email,
                users.c.display_name,
                users.c.password_change_required,
            )
            .join(users, users.c.id == agent_connections.c.user_id)
            .where(
                agent_connections.c.id == request.connection_id,
                agent_connections.c.revoked_at.is_(None),
                users.c.status == "active",
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    role = _valid_role(connection, row["user_id"], row["role_assignment_id"], now=now)
    if role is None:
        return None
    return Principal(
        user_id=row["user_id"],
        email=row["email"],
        display_name=row["display_name"],
        session_id=request.connection_id,
        csrf_token="",
        password_change_required=row["password_change_required"],
        active_role=role,
        agent_connection_id=request.connection_id,
    )


def revoke_agent_connection(
    connection: Connection,
    connection_id: UUID,
    *,
    reason: str,
    actor: Principal | None,
    now: datetime,
) -> bool:
    """Revoke at once: every token of the connection stops at its next use."""
    changed = connection.execute(
        update(agent_connections)
        .where(agent_connections.c.id == connection_id, agent_connections.c.revoked_at.is_(None))
        .values(revoked_at=now, revoked_reason=reason)
    ).rowcount
    if changed:
        _audit(
            connection,
            action="agent.connection_revoked",
            actor_user_id=None if actor is None else actor.user_id,
            actor_role=None if actor is None else _role_code(actor),
            connection_id=connection_id,
            now=now,
            details={"reason": reason},
        )
    return bool(changed)


def revoke_user_agent_connections(
    connection: Connection, user_id: UUID, *, reason: str, actor: Principal | None, now: datetime
) -> int:
    """Decision D8: deactivation and administrator password resets cut every connection."""
    ids = connection.execute(
        select(agent_connections.c.id).where(
            agent_connections.c.user_id == user_id, agent_connections.c.revoked_at.is_(None)
        )
    ).scalars()
    count = 0
    for connection_id in list(ids):
        count += revoke_agent_connection(
            connection, connection_id, reason=reason, actor=actor, now=now
        )
    return count


def revoke_own_agent_connection(
    connection: Connection, principal: Principal, connection_id: UUID, *, now: datetime
) -> None:
    owned = connection.execute(
        select(agent_connections.c.id).where(
            agent_connections.c.id == connection_id,
            agent_connections.c.user_id == principal.user_id,
            agent_connections.c.revoked_at.is_(None),
        )
    ).first()
    if owned is None:
        raise AgentAccessError(404, "not_found", "Resource not found.")
    revoke_agent_connection(
        connection, connection_id, reason="revoked_by_user", actor=principal, now=now
    )


def list_agent_connections(
    connection: Connection, user_id: UUID, *, now: datetime
) -> list[AgentConnectionView]:
    """The user's connections that aren't revoked, newest first."""
    rows = connection.execute(
        select(agent_connections, agent_clients.c.client_name, agent_clients.c.redirect_uris)
        .join(agent_clients, agent_clients.c.client_id == agent_connections.c.client_id)
        .where(agent_connections.c.user_id == user_id, agent_connections.c.revoked_at.is_(None))
        .order_by(agent_connections.c.created_at.desc(), agent_connections.c.id)
    ).mappings()
    roles = {item.id: item for item in valid_assignments(connection, user_id, now=now)}
    live_refresh = set(
        connection.execute(
            select(agent_tokens.c.connection_id).where(
                agent_tokens.c.kind == "refresh",
                agent_tokens.c.rotated_at.is_(None),
                agent_tokens.c.expires_at > now,
            )
        ).scalars()
    )
    views: list[AgentConnectionView] = []
    for row in rows:
        role = roles.get(row["role_assignment_id"])
        if role is None:
            status = "role_ended"
            names = _role_names(connection, row["role_assignment_id"])
        else:
            status = "active" if row["id"] in live_refresh else "expired"
            names = (role.role_code, role.role_name)
        uris = list(row["redirect_uris"])
        views.append(
            AgentConnectionView(
                id=row["id"],
                client_id=row["client_id"],
                client_name=row["client_name"],
                redirect_target=redirect_target(uris[0]) if uris else "",
                role=role,
                role_code=names[0],
                role_name=names[1],
                scopes=tuple(row["scopes"]),
                created_at=row["created_at"],
                last_used_at=row["last_used_at"],
                status=status,
            )
        )
    return views


def _role_names(connection: Connection, role_assignment_id: UUID) -> tuple[str, str]:
    row = connection.execute(
        select(roles.c.code, roles.c.name)
        .join(user_roles, user_roles.c.role_id == roles.c.id)
        .where(user_roles.c.id == role_assignment_id)
    ).first()
    return ("", "") if row is None else (row.code, row.name)


@dataclass(frozen=True, slots=True)
class AgentConnectionLabel:
    """How a connection is named to its user: the agent, and the role it acts in."""

    client_name: str | None
    role_code: str
    role_name: str


def agent_connection_labels(
    connection: Connection, connection_ids: Sequence[UUID]
) -> dict[UUID, AgentConnectionLabel]:
    if not connection_ids:
        return {}
    rows = connection.execute(
        select(agent_connections.c.id, agent_clients.c.client_name, roles.c.code, roles.c.name)
        .join(agent_clients, agent_clients.c.client_id == agent_connections.c.client_id)
        .join(user_roles, user_roles.c.id == agent_connections.c.role_assignment_id)
        .join(roles, roles.c.id == user_roles.c.role_id)
        .where(agent_connections.c.id.in_(set(connection_ids)))
    ).all()
    return {
        row.id: AgentConnectionLabel(
            client_name=row.client_name, role_code=row.code, role_name=row.name
        )
        for row in rows
    }
