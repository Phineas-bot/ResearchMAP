"""The MCP SDK's OAuth handlers, backed by identity's agent-access rules (ADR-016).

The SDK implements the protocol (metadata, client registration, PKCE, the token endpoint);
identity owns every rule and every record. Database work runs in the threadpool, since the
handlers are asynchronous.

The consent link carries its token in the URL fragment, which browsers never send to a
server, so it can't end up in an access log.
"""

from collections.abc import Callable
from functools import partial
from typing import Any, TypeVar

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl
from sqlalchemy import Engine
from starlette.concurrency import run_in_threadpool

from app.agents.settings import AgentAccessSettings
from app.identity.public import (
    AgentAccess,
    AgentAccessError,
    begin_agent_authorization,
    exchange_agent_code,
    get_agent_client,
    load_agent_code,
    load_agent_refresh,
    register_agent_client,
    revoke_agent_connection,
    rotate_agent_refresh,
    utc_now,
    verify_agent_access,
)

T = TypeVar("T")


def _same_resource(given: str, expected: str) -> bool:
    return given.rstrip("/") == expected.rstrip("/")


def access_token_model(token: str, access: AgentAccess) -> AccessToken:
    return AccessToken(
        token=token,
        client_id=access.client_id,
        scopes=list(access.scopes),
        expires_at=int(access.expires_at.timestamp()),
        resource=access.resource,
        subject=str(access.user_id),
        claims={
            "connection_id": str(access.connection_id),
            "role_assignment_id": str(access.role_assignment_id),
            "role_code": access.role_code,
        },
    )


class AgentOAuthProvider(
    OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]
):
    def __init__(self, engine: Engine, settings: AgentAccessSettings) -> None:
        self._engine = engine
        self._settings = settings

    async def _write(self, work: Callable[..., T], /, *args: Any, **kwargs: Any) -> T:
        def run() -> T:
            with self._engine.begin() as connection:
                return work(connection, *args, **kwargs)

        return await run_in_threadpool(run)

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        found = await self._write(get_agent_client, client_id)
        if found is None:
            return None
        return OAuthClientInformationFull.model_validate(found.registration)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        # Every client is public: PKCE protects the code exchange, so no secret is issued
        # or kept. The response tells the client so.
        client_info.token_endpoint_auth_method = "none"
        client_info.client_secret = None
        client_info.client_secret_expires_at = None
        registration = client_info.model_dump(mode="json", exclude_none=True)
        try:
            await self._write(
                partial(
                    register_agent_client,
                    client_id=str(client_info.client_id),
                    client_name=client_info.client_name,
                    redirect_uris=[str(uri) for uri in client_info.redirect_uris or []],
                    registration=registration,
                    now=utc_now(),
                )
            )
        except AgentAccessError as error:
            raise RegistrationError("invalid_redirect_uri", error.message) from error

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        # RFC 8707: every request names this server's MCP endpoint, so a token can't be
        # issued for an unstated audience.
        if not params.resource or not _same_resource(params.resource, self._settings.resource_url):
            raise AuthorizeError(
                "invalid_target",
                "Name ResearchMAP's MCP server as the resource: tokens here are only for it.",
            )
        try:
            token = await self._write(
                partial(
                    begin_agent_authorization,
                    client_id=str(client.client_id),
                    redirect_uri=str(params.redirect_uri),
                    redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
                    code_challenge=params.code_challenge,
                    scopes=params.scopes,
                    resource=self._settings.resource_url,
                    state=params.state,
                    now=utc_now(),
                )
            )
        except AgentAccessError as error:
            raise AuthorizeError("invalid_scope", error.message) from error
        return f"{self._settings.consent_url}#request={token}"

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        found = await self._write(
            partial(
                load_agent_code,
                client_id=str(client.client_id),
                code=authorization_code,
                now=utc_now(),
            )
        )
        if found is None:
            return None
        return AuthorizationCode(
            code=authorization_code,
            scopes=list(found.scopes),
            expires_at=found.expires_at.timestamp(),
            client_id=found.client_id,
            code_challenge=found.code_challenge,
            redirect_uri=AnyUrl(found.redirect_uri),
            redirect_uri_provided_explicitly=found.redirect_uri_provided_explicitly,
            resource=found.resource,
            subject=str(found.user_id),
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        def exchange(connection: Any) -> Any:
            code = load_agent_code(
                connection, str(client.client_id), authorization_code.code, now=utc_now()
            )
            if code is None:
                raise AgentAccessError(400, "invalid_grant", "This code is no longer valid.")
            return exchange_agent_code(
                connection, code, resource=self._settings.resource_url, now=utc_now()
            )

        try:
            issued = await self._write(exchange)
        except AgentAccessError as error:
            raise TokenError("invalid_grant", error.message) from error
        return OAuthToken(
            access_token=issued.access_token,
            token_type="Bearer",
            expires_in=issued.expires_in,
            scope=" ".join(issued.scopes),
            refresh_token=issued.refresh_token,
        )

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        found = await self._write(
            partial(
                load_agent_refresh,
                client_id=str(client.client_id),
                token=refresh_token,
                now=utc_now(),
            )
        )
        if found is None:
            return None
        return RefreshToken(
            token=refresh_token,
            client_id=found.client_id,
            scopes=list(found.scopes),
            expires_at=int(found.expires_at.timestamp()),
            resource=found.resource,
            subject=str(found.user_id),
        )

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        def rotate(connection: Any) -> Any:
            found = load_agent_refresh(
                connection, str(client.client_id), refresh_token.token, now=utc_now()
            )
            if found is None:
                raise AgentAccessError(
                    400, "invalid_grant", "This refresh token is no longer valid."
                )
            return rotate_agent_refresh(connection, found, scopes=scopes, now=utc_now())

        try:
            issued = await self._write(rotate)
        except AgentAccessError as error:
            raise TokenError("invalid_grant", error.message) from error
        return OAuthToken(
            access_token=issued.access_token,
            token_type="Bearer",
            expires_in=issued.expires_in,
            scope=" ".join(issued.scopes),
            refresh_token=issued.refresh_token,
        )

    async def load_access_token(self, token: str) -> AccessToken | None:
        access = await self._write(partial(verify_agent_access, token=token, now=utc_now()))
        return None if access is None else access_token_model(token, access)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        """RFC 7009: revoking either token ends the whole connection."""

        def revoke(connection: Any) -> None:
            connection_id: Any = None
            if isinstance(token, AccessToken):
                access = verify_agent_access(connection, token.token, now=utc_now())
                connection_id = None if access is None else access.connection_id
            else:
                found = load_agent_refresh(connection, token.client_id, token.token, now=utc_now())
                connection_id = None if found is None else found.connection_id
            if connection_id is not None:
                revoke_agent_connection(
                    connection, connection_id, reason="client_revoked", actor=None, now=utc_now()
                )

        await self._write(revoke)
