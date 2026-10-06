"""Connect to ResearchMAP's MCP server as a standard MCP client (RM-098).

    pip install "mcp>=2.3,<3"
    python mcp_client.py http://localhost:3000/api/mcp

The client registers itself and opens ResearchMAP's consent screen in your browser. It
waits for your answer at http://127.0.0.1:33418/callback, then lists the tools it may use
and calls get_me. Tokens are kept in memory only, so every run asks again.
"""

import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import anyio
import httpx2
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

CALLBACK_PORT = 33418
CALLBACK = f"http://127.0.0.1:{CALLBACK_PORT}/callback"


class MemoryStorage:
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


class Callback:
    """A one-shot local web server that receives the browser's return from consent."""

    def __init__(self) -> None:
        self.query: dict[str, list[str]] = {}
        self.received = threading.Event()
        callback = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                callback.query = parse_qs(urlsplit(self.path).query)
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"Done. You can close this tab and return to your terminal.")
                callback.received.set()

            def log_message(self, format: str, *args: object) -> None:
                pass

        self.server = HTTPServer(("127.0.0.1", CALLBACK_PORT), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    async def result(self) -> AuthorizationCodeResult:
        await anyio.to_thread.run_sync(self.received.wait)
        self.server.shutdown()
        if "error" in self.query:
            raise SystemExit(f"Not connected: {self.query['error'][0]}")
        return AuthorizationCodeResult(code=self.query["code"][0], state=self.query["state"][0])


async def open_browser(url: str) -> None:
    print(f"Opening ResearchMAP to allow this client:\n  {url}", flush=True)
    webbrowser.open(url)


async def main(endpoint: str) -> None:
    callback = Callback()
    auth = OAuthClientProvider(
        server_url=endpoint,
        client_metadata=OAuthClientMetadata(
            client_name="ResearchMAP example client",
            redirect_uris=[AnyUrl(CALLBACK)],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            token_endpoint_auth_method="none",
        ),
        storage=MemoryStorage(),
        redirect_handler=open_browser,
        callback_handler=callback.result,
    )
    async with (
        httpx2.AsyncClient(auth=auth, timeout=60) as http,
        Client(streamable_http_client(endpoint, http_client=http)) as client,
    ):
        tools = await client.list_tools()
        print(f"Connected. {len(tools.tools)} tools are available, for example:")
        for tool in tools.tools[:5]:
            print(f"  {tool.name}: {tool.description}")
        me = await client.call_tool("get_me", {})
        user = (me.structured_content or {}).get("user", {})
        role = (me.structured_content or {}).get("active_role") or {}
        print(f"Acting as {user.get('display_name')} ({role.get('role_name')}).")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python mcp_client.py <ResearchMAP MCP endpoint>")
    anyio.run(main, sys.argv[1])
