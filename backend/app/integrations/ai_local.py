"""Local LLM adapter for the AI Gateway.

Speaks the OpenAI-compatible chat-completions protocol that self-hosted runtimes such as
llama.cpp server, vLLM and Ollama serve. The operator points it at a model server on
institutional infrastructure, so calls are local and need no egress approval. It sends
no credentials, and pins the model name and revision it reports in provenance.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from app.integrations.ai_contract import (
    MAX_REPLY_CHARACTERS,
    AIProviderError,
    ProviderCall,
    ProviderLocality,
    ProviderReply,
)

ADAPTER_VERSION = "openai-compatible-chat-v1"
_MAX_RESPONSE_BYTES = 4 * MAX_REPLY_CHARACTERS


@dataclass(frozen=True, slots=True)
class LocalHttpResponse:
    status: int
    body: bytes


LocalHttpRequest = Callable[[Request, float], LocalHttpResponse]


def validate_endpoint(value: str) -> str:
    """Accept a plain http(s) base URL: no credentials, query or fragment."""
    parsed = urlsplit(value.strip())
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("must be an http(s) base URL without credentials, query or fragment")
    try:
        parsed.port  # noqa: B018 - raises for a malformed port
    except ValueError as error:
        raise ValueError("must have a valid port") from error
    return value.strip().rstrip("/")


def default_request(request: Request, timeout: float) -> LocalHttpResponse:
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310 - validated endpoint
            return LocalHttpResponse(response.status, response.read(_MAX_RESPONSE_BYTES + 1))
    except HTTPError as error:
        return LocalHttpResponse(error.code, b"")
    except TimeoutError as error:
        raise AIProviderError("timeout") from error
    except URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise AIProviderError("timeout") from error
        raise AIProviderError("unavailable") from error
    except OSError as error:
        raise AIProviderError("unavailable") from error


class LocalModelProvider:
    name = "local-llm"
    locality: ProviderLocality = "local"
    adapter_version = ADAPTER_VERSION

    def __init__(
        self,
        *,
        endpoint: str,
        model: str,
        model_revision: str,
        request: LocalHttpRequest = default_request,
    ) -> None:
        self._url = f"{validate_endpoint(endpoint)}/v1/chat/completions"
        self.model = model
        self.model_revision = model_revision
        self._request = request

    def complete(self, call: ProviderCall, timeout_seconds: float) -> ProviderReply:
        request = Request(
            self._url,
            data=json.dumps(chat_request_body(self.model, call)).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "ResearchMAP/1"},
            method="POST",
        )
        return parse_chat_reply(
            self._request(request, timeout_seconds), self.model, self.model_revision
        )


def chat_request_body(model: str, call: ProviderCall) -> dict[str, Any]:
    """An OpenAI-compatible chat-completions request asking for one JSON object."""
    user_message = {
        "task": call.task,
        "output_schema": call.output_schema,
        "inputs": [{"reference": item.reference, "text": item.text} for item in call.inputs],
    }
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": call.instructions},
            {"role": "user", "content": json.dumps(user_message, ensure_ascii=False)},
        ],
        "temperature": call.temperature,
        "max_tokens": call.max_output_tokens,
        "response_format": {"type": "json_object"},
        "stream": False,
    }


def parse_chat_reply(response: LocalHttpResponse, model: str, model_revision: str) -> ProviderReply:
    """The reply's content and the model the server says answered; any other shape fails."""
    if response.status != 200:
        raise AIProviderError("unavailable", "http_status", http_status=response.status)
    if len(response.body) > _MAX_RESPONSE_BYTES:
        raise AIProviderError("unavailable", "oversized_reply")
    try:
        payload: Any = json.loads(response.body)
        content = payload["choices"][0]["message"]["content"]
        reported_model = payload.get("model", model)
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise AIProviderError("unavailable", "malformed_reply") from error
    if not isinstance(content, str) or not isinstance(reported_model, str):
        # A reasoning model can spend the whole output budget before answering.
        raise AIProviderError("unavailable", "empty_reply")
    # Provenance names the model the server says answered, which may differ from the
    # one requested when the runtime serves a single model under its own label.
    return ProviderReply(
        content=content,
        model=reported_model.strip()[:200] or model,
        model_revision=model_revision,
    )
