"""Agent access settings (RM-098): off unless a deployment turns it on."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.system.settings import ConfigurationError

_TRUE = frozenset({"1", "true", "yes", "on"})
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})


@dataclass(frozen=True, slots=True)
class AgentAccessSettings:
    enabled: bool = False
    # The address people reach ResearchMAP at; the OAuth issuer and MCP resource derive
    # from it, so the browser's consent and the agent's tokens name the same place.
    base_url: str = ""
    # Decision D6: tool calls per connection per minute.
    calls_per_minute: int = 60
    # Decision D7: files up to this size go through tools; larger ones through the web app.
    max_file_bytes: int = 10 * 1024 * 1024

    @property
    def issuer_url(self) -> str:
        return self.base_url + "/api/oauth"

    @property
    def resource_url(self) -> str:
        return self.base_url + "/api/mcp"

    @property
    def consent_url(self) -> str:
        return self.base_url + "/connect-agent"

    def action_url(self, action_id: object) -> str:
        return f"{self.base_url}/connected-agents/actions/{action_id}"

    @classmethod
    def from_environment(cls, values: Mapping[str, str] | None = None) -> "AgentAccessSettings":
        env = os.environ if values is None else values
        enabled = env.get("AGENT_ACCESS_ENABLED", "").strip().lower() in _TRUE
        base_url = env.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
        calls = env.get("AGENT_TOOL_CALLS_PER_MINUTE", "").strip()
        errors: list[str] = []
        if enabled:
            parts = urlsplit(base_url)
            if parts.scheme not in {"http", "https"} or not parts.hostname:
                errors.append("AGENT_ACCESS_ENABLED needs PUBLIC_BASE_URL (http or https)")
            elif parts.scheme == "http" and parts.hostname not in _LOOPBACK:
                errors.append("PUBLIC_BASE_URL must use https outside this computer")
            elif parts.path not in {"", "/"} or parts.query or parts.fragment:
                errors.append("PUBLIC_BASE_URL must be an origin, without a path")
        if calls and (not calls.isdigit() or not 1 <= int(calls) <= 10_000):
            errors.append("AGENT_TOOL_CALLS_PER_MINUTE must be a whole number from 1 to 10000")
        if errors:
            raise ConfigurationError(
                "Invalid agent access configuration:\n- " + "\n- ".join(errors)
            )
        return cls(
            enabled=enabled,
            base_url=base_url,
            calls_per_minute=int(calls) if calls else 60,
        )
