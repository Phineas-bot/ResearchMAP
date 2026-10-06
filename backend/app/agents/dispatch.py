"""In-process calls to the REST API as an agent's user (ADR-016).

A tool never reimplements a rule: it sends the matching API request through the whole
FastAPI application, middleware included, so visibility, scope, validation, idempotency
and every domain rule apply exactly as they do for the user in the browser.

The agent's identity rides in the ASGI scope under `AGENT_REQUEST_SCOPE_KEY`. HTTP clients
can't set scope keys, so only this module can make a request act for an agent. Audit
records written while it runs are marked with the agent connection ("via agent").
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlencode

import anyio
from starlette.types import ASGIApp, Message

from app.governance_audit.public import agent_audit_scope
from app.identity.public import AGENT_REQUEST_SCOPE_KEY, AgentRequest

INTERNAL_HOST = "researchmap.internal"


@dataclass(frozen=True, slots=True)
class ApiResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes
    # The body went past the caller's limit and was not kept.
    truncated: bool = False

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "")

    @property
    def is_json(self) -> bool:
        return self.content_type.startswith(("application/json", "application/problem+json"))

    def json(self) -> Any:
        return json.loads(self.body) if self.body else None


async def call_api(
    app: ASGIApp,
    request: AgentRequest,
    *,
    query: Sequence[tuple[str, str]] = (),
    headers: Mapping[str, str] | None = None,
    body: bytes = b"",
    max_body: int | None = None,
) -> ApiResponse:
    """Send one request through the application as `request`'s agent connection."""
    header_list = [(b"host", INTERNAL_HOST.encode())]
    for name, value in (headers or {}).items():
        header_list.append((name.lower().encode("latin-1"), value.encode("latin-1")))
    if body:
        header_list.append((b"content-length", str(len(body)).encode()))
    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": request.method,
        "scheme": "http",
        "path": request.path,
        "raw_path": quote(request.path).encode(),
        "root_path": "",
        "query_string": urlencode(list(query)).encode(),
        "headers": header_list,
        "client": ("127.0.0.1", 0),
        "server": (INTERNAL_HOST, 80),
        "state": {},
        AGENT_REQUEST_SCOPE_KEY: request,
    }
    body_sent = False
    response_done = anyio.Event()
    status = 500
    response_headers: dict[str, str] = {}
    chunks: list[bytes] = []
    size = 0
    truncated = False

    async def receive() -> Message:
        nonlocal body_sent
        if not body_sent:
            body_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        await response_done.wait()
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        nonlocal status, size, truncated
        if message["type"] == "http.response.start":
            status = message["status"]
            for raw_name, raw_value in message.get("headers", []):
                response_headers[raw_name.decode("latin-1").lower()] = raw_value.decode("latin-1")
        elif message["type"] == "http.response.body":
            chunk = message.get("body", b"")
            size += len(chunk)
            if max_body is not None and size > max_body:
                truncated = True
                chunks.clear()
            elif not truncated:
                chunks.append(chunk)
            if not message.get("more_body", False):
                response_done.set()

    with agent_audit_scope(request.connection_id):
        await app(scope, receive, send)
    response_done.set()
    return ApiResponse(
        status=status,
        headers=response_headers,
        body=b"" if truncated else b"".join(chunks),
        truncated=truncated,
    )
