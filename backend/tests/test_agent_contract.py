"""The official MCP SDK client connects over real HTTP, as Claude Code would (RM-098)."""

import socket
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import anyio
import httpx
import httpx2
import pytest
import uvicorn
from api_support import API, PASSWORD
from conftest import AppFactory
from mcp import Client
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)
from pydantic import AnyUrl
from sqlalchemy import Engine, text

from app.agents.settings import AgentAccessSettings
from app.identity.public import utc_now
from app.organization.public import semester_containing

pytestmark = pytest.mark.postgres


class MemoryStorage:
    """Where a client keeps its registration and tokens; here, for one test."""

    def __init__(self) -> None:
        self.tokens: OAuthToken | None = None
        self.client: OAuthClientInformationFull | None = None

    async def get_tokens(self) -> OAuthToken | None:
        return self.tokens

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self.tokens = tokens

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        return self.client

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self.client = client_info


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@contextmanager
def _serving(app: Any, port: int) -> Generator[None]:
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not server.started:
        assert thread.is_alive() and time.monotonic() < deadline, "the server did not start"
        time.sleep(0.05)
    try:
        yield
    finally:
        server.should_exit = True
        thread.join(timeout=30)


def test_an_sdk_client_connects_with_oauth_and_uses_tools(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    app = app_factory(agent_access=AgentAccessSettings(enabled=True, base_url=base)).app
    consents: list[str] = []
    with database.connect() as connection:
        current = semester_containing(connection, utc_now().date())
    assert current is not None
    semester_id = str(current.id)

    async def run() -> tuple[Any, Any, Any]:
        async with httpx.AsyncClient(base_url=base) as browser:
            signed_in = await browser.post(
                f"{API}/auth/sign-in",
                json={"email": "researcher@researchmap.test", "password": PASSWORD},
            )
            me = signed_in.json()
            approved: dict[str, AuthorizationCodeResult] = {}

            async def open_in_browser(authorization_url: str) -> None:
                # The browser follows the agent's link to ResearchMAP's consent screen, where
                # the signed-in user allows the agent, acting as a researcher.
                answer = await browser.get(authorization_url, follow_redirects=False)
                consent_url = answer.headers["location"]
                assert consent_url.startswith(f"{base}/connect-agent#request=")
                consents.append(consent_url)
                allowed = await browser.post(
                    f"{API}/agent-authorizations/approve",
                    json={
                        "token": consent_url.split("#request=", 1)[1],
                        "role_assignment_id": me["active_role"]["assignment_id"],
                        "allow_write": True,
                    },
                    headers={"X-CSRF-Token": me["csrf_token"]},
                )
                redirect_to = str(allowed.json()["redirect_to"])
                query = parse_qs(urlsplit(redirect_to).query)
                approved["result"] = AuthorizationCodeResult(
                    code=query["code"][0], state=query["state"][0]
                )

            async def callback() -> AuthorizationCodeResult:
                return approved["result"]

            auth = OAuthClientProvider(
                server_url=f"{base}/api/mcp",
                client_metadata=OAuthClientMetadata(
                    client_name="Contract test agent",
                    redirect_uris=[AnyUrl("http://127.0.0.1:33418/callback")],
                    grant_types=["authorization_code", "refresh_token"],
                    response_types=["code"],
                    token_endpoint_auth_method="none",
                ),
                storage=MemoryStorage(),
                redirect_handler=open_in_browser,
                callback_handler=callback,
            )
            async with (
                httpx2.AsyncClient(auth=auth, timeout=60) as http,
                Client(streamable_http_client(f"{base}/api/mcp", http_client=http)) as client,
            ):
                listed = await client.list_tools()
                me_result = await client.call_tool("get_me", {})
                created = await client.call_tool(
                    "create_proposal",
                    {
                        "body": {
                            "research_type": "BSC_PROJECT",
                            "semester_id": semester_id,
                            "title": "Drafted by an SDK client",
                            "abstract": "Occupancy-aware heating for teaching buildings.",
                        }
                    },
                )
            return listed, me_result, created

    with _serving(app, port):
        listed, me_result, created = anyio.run(run)

    names = {tool.name for tool in listed.tools}
    assert {"get_me", "create_proposal", "decide_proposal", "get_prepared_action"} <= names
    assert me_result.is_error is False
    assert me_result.structured_content["user"]["email"] == "researcher@researchmap.test"
    assert created.is_error is False
    assert len(consents) == 1
    with database.connect() as connection:
        connected = connection.execute(
            text(
                "SELECT c.client_name, x.scopes FROM agent_connections x "
                "JOIN agent_clients c ON c.client_id = x.client_id"
            )
        ).one()
    assert connected.client_name == "Contract test agent"
    assert connected.scopes == ["researchmap.read", "researchmap.write"]
