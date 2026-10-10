"""Cloud LLM adapter for the AI Gateway: Google Gemini (RM-099, ADR-017).

Gemini serves the same OpenAI-compatible chat-completions protocol as the local adapter,
so only the address and the credential differ. It is an external provider: the gateway
sends it nothing unless the egress policy approves the provider, task and data class,
which only the temporary demonstration policy does.

The API key is a secret. It is sent only in the ``Authorization`` header, kept in a
private attribute, and never appears in provenance, logs, errors or responses.
"""

import json
from typing import Literal, get_args
from urllib.parse import urlsplit
from urllib.request import Request

from app.integrations.ai_contract import ProviderCall, ProviderLocality, ProviderReply
from app.integrations.ai_local import (
    LocalHttpRequest,
    chat_request_body,
    default_request,
    parse_chat_reply,
)

ADAPTER_VERSION = "gemini-openai-compatible-chat-v1"
PROVIDER_NAME = "gemini"
DEFAULT_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/openai"
DEFAULT_MODEL = "gemini-3.8-flash"
# Gemini models are versioned by name and served by Google; there is no separate revision.
MODEL_REVISION = "provider-managed"
# Gemini 3 models always reason before answering; the effort bounds how long. Low keeps
# grounded extraction tasks inside the gateway's timeout and output-token budget.
ReasoningEffort = Literal["minimal", "low", "medium", "high"]
REASONING_EFFORTS: tuple[ReasoningEffort, ...] = get_args(ReasoningEffort)
DEFAULT_REASONING_EFFORT: ReasoningEffort = "low"


def validate_cloud_endpoint(value: str) -> str:
    """Accept an https base URL without credentials, query or fragment."""
    parsed = urlsplit(value.strip())
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("must be an https base URL without credentials, query or fragment")
    return value.strip().rstrip("/")


class CloudModelProvider:
    name = PROVIDER_NAME
    locality: ProviderLocality = "external"
    adapter_version = ADAPTER_VERSION

    def __init__(
        self,
        *,
        api_key: str,
        model: str = DEFAULT_MODEL,
        endpoint: str = DEFAULT_ENDPOINT,
        reasoning_effort: ReasoningEffort = DEFAULT_REASONING_EFFORT,
        request: LocalHttpRequest = default_request,
    ) -> None:
        if not api_key.strip():
            raise ValueError("the API key is required")
        self._url = f"{validate_cloud_endpoint(endpoint)}/chat/completions"
        self._api_key = api_key.strip()
        self.model = model
        self.reasoning_effort = reasoning_effort
        # Provenance records the effort with the model, since it shapes the output.
        self.model_revision = f"{MODEL_REVISION}; reasoning_effort={reasoning_effort}"
        self._request = request

    def __repr__(self) -> str:
        # Never the key.
        return f"CloudModelProvider(provider={self.name!r}, model={self.model!r})"

    def complete(self, call: ProviderCall, timeout_seconds: float) -> ProviderReply:
        request = Request(
            self._url,
            data=json.dumps(
                chat_request_body(self.model, call) | {"reasoning_effort": self.reasoning_effort}
            ).encode(),
            headers={
                "Content-Type": "application/json",
                "User-Agent": "ResearchMAP/1",
                "Authorization": f"Bearer {self._api_key}",
            },
            method="POST",
        )
        return parse_chat_reply(
            self._request(request, timeout_seconds), self.model, self.model_revision
        )
