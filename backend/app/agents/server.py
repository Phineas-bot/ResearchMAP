"""The MCP server for user-directed agents (RM-098, ADR-016).

Streamable HTTP at `/api/mcp`, stateless, so every request is authenticated on its own and
a revoked connection stops at its next call. Tools come from the catalogue: reads and
non-decision writes run through the REST API as the user; decisions are prepared and wait
for the user's confirmation in ResearchMAP. Every call is audited "via agent" and limited
per connection (decision D6).
"""

import time
from collections import defaultdict, deque
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import mcp_types as types
from fastapi import FastAPI
from mcp.server.auth.middleware.auth_context import AuthContextMiddleware, get_access_token
from mcp.server.auth.middleware.bearer_auth import (
    AuthenticatedUser,
    BearerAuthBackend,
    RequireAuthMiddleware,
)
from mcp.server.auth.provider import AccessToken, ProviderTokenVerifier
from mcp.server.auth.routes import (
    build_metadata,
    build_resource_metadata_url,
    create_auth_routes,
    create_protected_resource_routes,
)
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AnyHttpUrl
from sqlalchemy import Engine
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.types import Receive, Scope, Send

from app.agents.actions import (
    AgentAction,
    AgentActionError,
    cancel_action_for_connection,
    get_action_for_connection,
    prepare_action,
)
from app.agents.catalogue import Kind
from app.agents.dispatch import call_api
from app.agents.oauth import AgentOAuthProvider
from app.agents.settings import AgentAccessSettings
from app.agents.tools import (
    ToolDefinition,
    ToolInputError,
    build_tools,
    error_result,
    message_result,
    prepare_request,
    to_result,
    without_secrets,
)
from app.governance_audit.public import agent_audit_scope, record_audit
from app.identity.public import (
    AGENT_SCOPES,
    SCOPE_READ,
    SCOPE_WRITE,
    AgentRequest,
    role_capabilities,
    utc_now,
)
from app.system.observability import current_correlation_id

# Decision D7, plus room for base64 and the JSON-RPC envelope.
MAX_MCP_BODY = 16 * 1024 * 1024
_ACTION_TOOLS = ("get_prepared_action", "cancel_prepared_action")

INSTRUCTIONS = (
    "ResearchMAP is ICT University's research workspace. You act as one user, in the one "
    "role they chose when they connected you, and you can do everything that role can do "
    "in ResearchMAP. Decisions (approvals, rejections, reviews, publication, validations, "
    "assignments, account and role changes) are only prepared: tell the user to confirm "
    "them at the link the tool returns. Nothing you prepare runs until they do. The user "
    "is responsible for what you read and do."
)


@dataclass(frozen=True, slots=True)
class Caller:
    """Who a tool call comes from, from its verified access token."""

    connection_id: UUID
    user_id: UUID
    role_code: str
    scopes: tuple[str, ...]

    @property
    def can_write(self) -> bool:
        return SCOPE_WRITE in self.scopes

    @classmethod
    def from_token(cls, token: AccessToken) -> "Caller":
        claims = token.claims or {}
        return cls(
            connection_id=UUID(str(claims["connection_id"])),
            user_id=UUID(str(token.subject)),
            role_code=str(claims["role_code"]),
            scopes=tuple(token.scopes),
        )


class RateLimiter:
    """At most `per_minute` calls per connection in any rolling minute (decision D6)."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._per_minute = per_minute
        self._clock = clock
        self._calls: dict[UUID, deque[float]] = defaultdict(deque)

    def allow(self, key: UUID) -> bool:
        now = self._clock()
        calls = self._calls[key]
        while calls and now - calls[0] >= 60:
            calls.popleft()
        if len(calls) >= self._per_minute:
            return False
        calls.append(now)
        return True


def _kind_for(tool: ToolDefinition, caller: Caller) -> Kind:
    kind = tool.operation.kind
    if kind is Kind.WORKFLOW:
        # A researcher's own workflow step; for any other role, a decision.
        return Kind.WRITE if caller.role_code == "researcher" else Kind.CONFIRM
    return kind


def _action_view(action: AgentAction, settings: AgentAccessSettings) -> dict[str, Any]:
    return {
        "action_id": str(action.id),
        "tool": action.tool,
        "status": action.status.lower(),
        # Confirmed, but the server stopped mid-run: the user can confirm it again.
        "stalled": action.stalled,
        "confirm_url": settings.action_url(action.id),
        "expires_at": action.expires_at.isoformat(),
        "result_status": action.result_status,
        "result": without_secrets(action.result),
    }


_ACTION_ID_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"action_id": {"type": "string", "format": "uuid"}},
    "required": ["action_id"],
    "additionalProperties": False,
}


class AgentGateway:
    """Builds the MCP server and the OAuth routes, and runs tool calls."""

    def __init__(self, app: FastAPI, engine: Engine, settings: AgentAccessSettings) -> None:
        self._app = app
        self._engine = engine
        self.settings = settings
        self.limiter = RateLimiter(settings.calls_per_minute)
        self._tools: dict[str, ToolDefinition] | None = None
        self.provider = AgentOAuthProvider(engine, settings)
        self.server: Server[Any] = Server(
            "ResearchMAP",
            version="1.0",
            instructions=INSTRUCTIONS,
            on_list_tools=self._list_tools,
            on_call_tool=self._call_tool,
        )
        self.session_manager = self._new_session_manager()

    def _new_session_manager(self) -> StreamableHTTPSessionManager:
        host = urlsplit(self.settings.base_url).hostname or "localhost"
        origin = self.settings.base_url
        return StreamableHTTPSessionManager(
            app=self.server,
            json_response=True,
            stateless=True,
            security_settings=TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=[host, f"{host}:*"],
                allowed_origins=[origin, f"{urlsplit(origin).scheme}://{host}:*"],
            ),
            max_request_body_size=MAX_MCP_BODY,
        )

    @asynccontextmanager
    async def run(self) -> AsyncGenerator[None]:
        """The MCP transport, for as long as the application runs.

        A session manager runs only once, so every run gets a new one.
        """
        self.session_manager = self._new_session_manager()
        async with self.session_manager.run():
            yield

    async def _transport(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.session_manager.handle_request(scope, receive, send)

    @property
    def tools(self) -> dict[str, ToolDefinition]:
        # Built on first use, once every API route is registered.
        if self._tools is None:
            self._tools = build_tools(self._app)
        return self._tools

    def mount(self) -> None:
        """Add the MCP endpoint, the OAuth endpoints and discovery to the application."""
        issuer = AnyHttpUrl(self.settings.issuer_url)
        resource = AnyHttpUrl(self.settings.resource_url)
        verifier = ProviderTokenVerifier(self.provider)
        mcp_endpoint = AuthenticationMiddleware(
            AuthContextMiddleware(
                RequireAuthMiddleware(
                    self._transport,
                    [SCOPE_READ],
                    build_resource_metadata_url(resource),
                )
            ),
            backend=BearerAuthBackend(verifier, resource_server_url=resource),
        )
        registration = ClientRegistrationOptions(
            enabled=True, valid_scopes=list(AGENT_SCOPES), default_scopes=list(AGENT_SCOPES)
        )
        revocation = RevocationOptions(enabled=True)
        oauth = Starlette(
            routes=create_auth_routes(
                provider=self.provider,
                issuer_url=issuer,
                client_registration_options=registration,
                revocation_options=revocation,
            )
        )
        metadata = build_metadata(issuer, None, registration, revocation)
        metadata.token_endpoint_auth_methods_supported = ["none"]

        def authorization_server_metadata(_: Request) -> Response:
            return JSONResponse(
                metadata.model_dump(mode="json", exclude_none=True),
                headers={"Cache-Control": "public, max-age=3600"},
            )

        issuer_path = urlsplit(self.settings.issuer_url).path
        routes = self._app.router.routes
        routes.append(Route("/api/mcp", endpoint=mcp_endpoint))
        routes.append(Mount("/api/oauth", app=oauth))
        # RFC 8414: the issuer has a path, so its metadata sits at the root with the path
        # appended.
        routes.append(
            Route(
                "/.well-known/oauth-authorization-server" + issuer_path,
                endpoint=authorization_server_metadata,
                methods=["GET"],
            )
        )
        routes.extend(
            create_protected_resource_routes(
                resource_url=resource,
                authorization_servers=[issuer],
                scopes_supported=list(AGENT_SCOPES),
                resource_name="ResearchMAP",
            )
        )

    # --- MCP handlers --------------------------------------------------------------------

    def _caller(self, ctx: ServerRequestContext[Any, Any]) -> Caller | None:
        request = ctx.request
        user = getattr(request, "user", None)
        if isinstance(user, AuthenticatedUser):
            return Caller.from_token(user.access_token)
        token = get_access_token()
        return None if token is None else Caller.from_token(token)

    async def _list_tools(
        self,
        ctx: ServerRequestContext[Any, Any],
        params: types.PaginatedRequestParams | None,
    ) -> types.ListToolsResult:
        caller = self._caller(ctx)
        if caller is None:
            return types.ListToolsResult(tools=[])
        capabilities = role_capabilities(caller.role_code)
        listed = [
            tool.as_tool(kind=_kind_for(tool, caller))
            for tool in self.tools.values()
            if tool.available_to(capabilities, can_write=caller.can_write)
        ]
        listed.append(
            types.Tool(
                name="get_prepared_action",
                description="The status and result of a decision you prepared.",
                input_schema=_ACTION_ID_SCHEMA,
                annotations=types.ToolAnnotations(read_only_hint=True),
            )
        )
        if caller.can_write:
            listed.append(
                types.Tool(
                    name="cancel_prepared_action",
                    description="Take back a decision you prepared, before the user decides it.",
                    input_schema=_ACTION_ID_SCHEMA,
                )
            )
        return types.ListToolsResult(tools=listed)

    async def _call_tool(
        self,
        ctx: ServerRequestContext[Any, Any],
        params: types.CallToolRequestParams,
    ) -> types.CallToolResult:
        caller = self._caller(ctx)
        if caller is None:
            return error_result("authentication_required", "Connect this agent again.")
        if not self.limiter.allow(caller.connection_id):
            return error_result(
                "rate_limited",
                f"This connection made {self.settings.calls_per_minute} calls in the last "
                "minute. Wait a moment and try again.",
            )
        arguments = dict(params.arguments or {})
        if params.name in _ACTION_TOOLS:
            return await self._action_tool(params.name, arguments, caller)
        tool = self.tools.get(params.name)
        if tool is None or not tool.available_to(
            role_capabilities(caller.role_code), can_write=caller.can_write
        ):
            await self._audit_call(caller, params.name, 403)
            return error_result("tool_not_available", "This connection can't use that tool.")
        kind = _kind_for(tool, caller)
        try:
            prepared = prepare_request(tool, arguments, max_file_bytes=self.settings.max_file_bytes)
        except ToolInputError as error:
            await self._audit_call(caller, tool.name, 422)
            return error_result("invalid_arguments", str(error))
        if kind is Kind.CONFIRM:
            result = await self._prepare(tool, prepared, caller)
            # 202 Accepted: prepared, not done. It runs when the user confirms it.
            await self._audit_call(caller, tool.name, 202)
            return result
        headers = dict(prepared.headers)
        request_id = current_correlation_id()
        if request_id:
            headers["x-request-id"] = request_id
        response = await call_api(
            self._app,
            AgentRequest(
                connection_id=caller.connection_id,
                method=prepared.method,
                path=prepared.path,
                writes_allowed=caller.can_write,
            ),
            query=prepared.query,
            headers=headers,
            body=prepared.body,
            max_body=self.settings.max_file_bytes if tool.operation.binary else None,
        )
        await self._audit_call(caller, tool.name, response.status)
        return to_result(tool, response, max_file_bytes=self.settings.max_file_bytes)

    async def _prepare(
        self, tool: ToolDefinition, prepared: Any, caller: Caller
    ) -> types.CallToolResult:
        def store() -> AgentAction:
            with self._engine.begin() as connection, agent_audit_scope(caller.connection_id):
                return prepare_action(
                    connection,
                    connection_id=caller.connection_id,
                    user_id=caller.user_id,
                    role_code=caller.role_code,
                    tool=tool.name,
                    method=prepared.method,
                    path=prepared.path,
                    query=list(prepared.query),
                    body=prepared.json_body,
                    idempotency_key=prepared.idempotency_key or "",
                    now=utc_now(),
                )

        action = await run_in_threadpool(store)
        view = _action_view(action, self.settings)
        view["message"] = (
            "Prepared, not done. Ask the user to open the confirm_url, signed in to "
            "ResearchMAP, and confirm it. It expires unconfirmed after 24 hours."
        )
        return message_result(view)

    async def _action_tool(
        self, name: str, arguments: dict[str, Any], caller: Caller
    ) -> types.CallToolResult:
        try:
            action_id = UUID(str(arguments.get("action_id")))
        except ValueError:
            await self._audit_call(caller, name, 422)
            return error_result("invalid_arguments", "action_id must be a UUID.")
        if name == "cancel_prepared_action" and not caller.can_write:
            await self._audit_call(caller, name, 403)
            return error_result("tool_not_available", "This connection can't use that tool.")

        def run() -> AgentAction:
            with self._engine.begin() as connection, agent_audit_scope(caller.connection_id):
                if name == "cancel_prepared_action":
                    return cancel_action_for_connection(
                        connection, action_id, connection_id=caller.connection_id, now=utc_now()
                    )
                return get_action_for_connection(
                    connection, action_id, connection_id=caller.connection_id, now=utc_now()
                )

        try:
            action = await run_in_threadpool(run)
        except AgentActionError as error:
            await self._audit_call(caller, name, error.status)
            return error_result(error.code, error.message)
        await self._audit_call(caller, name, 200)
        return message_result(_action_view(action, self.settings))

    async def _audit_call(self, caller: Caller, tool: str, status: int) -> None:
        """Every call within the rate limit, by tool name and HTTP status only.

        Refused calls record the status the API would have answered (403, 422), and
        prepared decisions 202. Calls over the rate limit aren't recorded, so a runaway
        agent can't flood the audit log.
        """

        def write() -> None:
            with self._engine.begin() as connection, agent_audit_scope(caller.connection_id):
                record_audit(
                    connection,
                    action="agent.tool_called",
                    resource_type="agent_connection",
                    resource_id=caller.connection_id,
                    actor_user_id=caller.user_id,
                    actor_role=caller.role_code,
                    occurred_at=utc_now(),
                    # The name comes from the agent: keep it to a tool name's length.
                    details={"tool": tool[:100], "status": status},
                )

        await run_in_threadpool(write)
