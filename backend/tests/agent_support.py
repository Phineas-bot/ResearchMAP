"""An MCP client's steps, done by hand: register, authorize, consent, tokens, tool calls."""

import base64
import hashlib
import secrets
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlsplit

from api_support import API, body, csrf
from conftest import AppFactory
from fastapi.testclient import TestClient
from research_support import Actor

from app.agents.settings import AgentAccessSettings

AGENT = AgentAccessSettings(enabled=True, base_url="http://localhost")
REDIRECT = "http://localhost:9999/callback"
RESOURCE = "http://localhost/api/mcp"
READ_WRITE = "researchmap.read researchmap.write"


@dataclass
class Agent:
    client: TestClient
    client_id: str
    access_token: str
    refresh_token: str
    scope: str


def agent_client(app_factory: AppFactory) -> TestClient:
    return app_factory(agent_access=AGENT)


def person(app_factory: AppFactory, name: str, role_code: str | None = None) -> Actor:
    actor = Actor(app_factory(agent_access=AGENT), name)
    return actor.act_as(role_code) if role_code else actor


def register(client: TestClient, *, name: str = "Test agent", **extra: Any) -> str:
    response = client.post(
        "/api/oauth/register",
        json={
            "client_name": name,
            "redirect_uris": [REDIRECT],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return str(body(response)["client_id"])


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    return verifier, challenge


def authorize(
    client: TestClient,
    client_id: str,
    challenge: str,
    *,
    scope: str = READ_WRITE,
    resource: str | None = RESOURCE,
    state: str = "state-123",
) -> str:
    """The consent token the authorization endpoint sends the browser to."""
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": REDIRECT,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
        "scope": scope,
    }
    if resource is not None:
        params["resource"] = resource
    response = client.get("/api/oauth/authorize", params=params, follow_redirects=False)
    assert response.status_code == 302, response.text
    location = response.headers["location"]
    assert location.startswith("http://localhost/connect-agent#request=")
    return location.split("#request=", 1)[1]


def consent(
    actor: Actor, token: str, *, role_code: str | None = None, allow_write: bool = True
) -> str:
    """The user allows the agent; returns the code from the redirect."""
    role = next(
        item
        for item in actor.me["roles"]
        if role_code is None
        and item["assignment_id"] == actor.me["active_role"]["assignment_id"]
        or item["role_code"] == role_code
    )
    response = actor.client.post(
        f"{API}/agent-authorizations/approve",
        json={
            "token": token,
            "role_assignment_id": role["assignment_id"],
            "allow_write": allow_write,
        },
        headers=csrf(actor.me),
    )
    assert response.status_code == 200, response.text
    query = parse_qs(urlsplit(str(body(response)["redirect_to"])).query)
    assert query["state"] == ["state-123"]
    return query["code"][0]


def exchange(client: TestClient, client_id: str, code: str, verifier: str) -> Any:
    return client.post(
        "/api/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT,
            "client_id": client_id,
            "code_verifier": verifier,
            "resource": RESOURCE,
        },
    )


def connect(
    app_factory: AppFactory,
    actor: Actor,
    *,
    role_code: str | None = None,
    allow_write: bool = True,
    name: str = "Test agent",
) -> Agent:
    client = agent_client(app_factory)
    client_id = register(client, name=name)
    verifier, challenge = pkce()
    token = authorize(client, client_id, challenge)
    code = consent(actor, token, role_code=role_code, allow_write=allow_write)
    response = exchange(client, client_id, code, verifier)
    assert response.status_code == 200, response.text
    tokens = body(response)
    return Agent(
        client=client,
        client_id=client_id,
        access_token=tokens["access_token"],
        refresh_token=tokens["refresh_token"],
        scope=tokens["scope"],
    )


def mcp(
    agent: Agent | TestClient,
    method: str,
    params: dict[str, Any] | None = None,
    *,
    token: str | None = None,
) -> Any:
    """One JSON-RPC request to the MCP endpoint; returns the HTTP response."""
    client = agent.client if isinstance(agent, Agent) else agent
    bearer = (
        token if token is not None else (agent.access_token if isinstance(agent, Agent) else "")
    )
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "MCP-Protocol-Version": "2025-11-25",
    }
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    return client.post(
        "/api/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        headers=headers,
    )


def tools(agent: Agent) -> dict[str, Any]:
    response = mcp(agent, "tools/list")
    assert response.status_code == 200, response.text
    return {tool["name"]: tool for tool in response.json()["result"]["tools"]}


def call(agent: Agent, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """A tools/call result: `structuredContent`, `isError` and `content`."""
    response = mcp(agent, "tools/call", {"name": name, "arguments": arguments or {}})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "result" in payload, payload
    return payload["result"]
