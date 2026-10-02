"""The local LLM adapter, its configuration, and the app's tolerance of a missing model."""

import json
import re
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request

import pytest
from fastapi.testclient import TestClient

from app.integrations.ai_local import LocalHttpResponse
from app.integrations.public import (
    AIGateway,
    AIGatewaySettings,
    AIInput,
    AIProviderError,
    AIRequest,
    AISucceeded,
    AIUnavailable,
    LocalModelProvider,
    ProviderCall,
    ProviderInput,
    build_ai_gateway,
)
from app.main import create_app
from app.system.settings import ConfigurationError

CALL = ProviderCall(
    task="summarize_document",
    instructions="Summarise.",
    inputs=(ProviderInput("submission_version:7f1c/chunk:1", "Sensor study text."),),
    output_schema={"type": "object"},
    temperature=0.0,
    max_output_tokens=256,
)
CONTENT = json.dumps(
    {"summary": "A sensor study.", "source_references": ["submission_version:7f1c/chunk:1"]}
)


def completion(content: Any = CONTENT, model: str = "llama-3.1-8b-instruct") -> bytes:
    return json.dumps(
        {"model": model, "choices": [{"message": {"role": "assistant", "content": content}}]}
    ).encode()


class Transport:
    def __init__(self, *outcomes: LocalHttpResponse | BaseException) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[tuple[Request, float]] = []

    def __call__(self, request: Request, timeout: float) -> LocalHttpResponse:
        self.requests.append((request, timeout))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def provider(transport: Transport) -> LocalModelProvider:
    return LocalModelProvider(
        endpoint="http://llm.internal:8080/",
        model="llama-3.1-8b-instruct",
        model_revision="Q4_K_M-2024-07-23",
        request=transport,
    )


def test_adapter_sends_a_structured_chat_request_without_credentials() -> None:
    transport = Transport(LocalHttpResponse(200, completion()))

    reply = provider(transport).complete(CALL, 12.5)

    [(request, timeout)] = transport.requests
    assert request.full_url == "http://llm.internal:8080/v1/chat/completions"
    assert request.get_method() == "POST"
    assert timeout == 12.5
    assert not any(header.lower() == "authorization" for header in request.headers)
    body = json.loads(request.data)  # type: ignore[arg-type]
    assert body["model"] == "llama-3.1-8b-instruct"
    assert body["temperature"] == 0.0
    assert body["max_tokens"] == 256
    assert body["response_format"] == {"type": "json_object"}
    system, user = body["messages"]
    assert system == {"role": "system", "content": "Summarise."}
    sent = json.loads(user["content"])
    assert sent["task"] == "summarize_document"
    assert sent["inputs"] == [
        {"reference": "submission_version:7f1c/chunk:1", "text": "Sensor study text."}
    ]
    assert (reply.content, reply.model, reply.model_revision) == (
        CONTENT,
        "llama-3.1-8b-instruct",
        "Q4_K_M-2024-07-23",
    )


def test_adapter_records_the_model_the_server_reports() -> None:
    reply = provider(Transport(LocalHttpResponse(200, completion(model="served-model")))).complete(
        CALL, 5
    )

    assert reply.model == "served-model"


@pytest.mark.parametrize(
    ("outcome", "kind"),
    [
        (LocalHttpResponse(503, b""), "unavailable"),
        (LocalHttpResponse(200, b"<html>gateway error</html>"), "unavailable"),
        (LocalHttpResponse(200, json.dumps({"choices": []}).encode()), "unavailable"),
        (LocalHttpResponse(200, completion(content=None)), "unavailable"),
        (AIProviderError("timeout"), "timeout"),
    ],
    ids=["http-error", "not-json", "no-choices", "no-content", "timeout"],
)
def test_adapter_classifies_failures(outcome: LocalHttpResponse | BaseException, kind: str) -> None:
    with pytest.raises(AIProviderError) as error:
        provider(Transport(outcome)).complete(CALL, 5)

    assert error.value.kind == kind


def test_default_transport_classifies_network_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.integrations import ai_local

    for raised, kind in (
        (URLError(ConnectionRefusedError("refused")), "unavailable"),
        (URLError(TimeoutError("timed out")), "timeout"),
        (TimeoutError("timed out"), "timeout"),
    ):

        def fail(*_: object, raised: BaseException = raised, **__: object) -> None:
            raise raised

        monkeypatch.setattr(ai_local, "urlopen", fail)
        with pytest.raises(AIProviderError) as error:
            LocalModelProvider(
                endpoint="http://llm.internal:8080", model="m", model_revision="r"
            ).complete(CALL, 1)
        assert error.value.kind == kind


def test_gateway_with_the_local_adapter_validates_and_attributes_output() -> None:
    transport = Transport(LocalHttpResponse(200, completion()))
    gateway = AIGateway(provider(transport))

    result = gateway.run(
        AIRequest(
            task="summarize_document",
            purpose="draft summary",
            inputs=(
                AIInput(
                    reference="submission_version:7f1c/chunk:1",
                    data_class="research_content",
                    text="Sensor study text.",
                ),
            ),
        )
    )

    assert isinstance(result, AISucceeded)
    assert result.provenance.provider == "local-llm"
    assert result.provenance.adapter_version == "openai-compatible-chat-v1"
    assert result.provenance.model_revision == "Q4_K_M-2024-07-23"


# Configuration


def test_gateway_is_disabled_by_default() -> None:
    settings = AIGatewaySettings.from_environment({})

    assert settings.mode == "disabled"
    assert build_ai_gateway(settings).health().state == "disabled"


def test_local_mode_requires_an_endpoint_and_a_pinned_model() -> None:
    with pytest.raises(ConfigurationError) as error:
        AIGatewaySettings.from_environment({"AI_GATEWAY_MODE": "local"})

    message = str(error.value)
    assert "AI_LOCAL_ENDPOINT" in message
    assert "AI_LOCAL_MODEL " in message
    assert "AI_LOCAL_MODEL_REVISION" in message


@pytest.mark.parametrize(
    "environment",
    [
        {"AI_GATEWAY_MODE": "cloud"},
        {"AI_LOCAL_ENDPOINT": "ftp://llm.internal"},
        {"AI_LOCAL_ENDPOINT": "http://user:secret@llm.internal"},
        {"AI_LOCAL_ENDPOINT": "http://llm.internal?api_key=secret"},
        {"AI_LOCAL_ENDPOINT": "http://llm.internal:notaport"},
        {"AI_TIMEOUT_SECONDS": "0"},
        {"AI_MAX_ATTEMPTS": "9"},
        {"AI_CIRCUIT_FAILURE_THRESHOLD": "lots"},
    ],
)
def test_unsafe_or_malformed_configuration_is_rejected(environment: dict[str, str]) -> None:
    valid = {
        "AI_GATEWAY_MODE": "local",
        "AI_LOCAL_ENDPOINT": "http://llm.internal:8080",
        "AI_LOCAL_MODEL": "llama-3.1-8b-instruct",
        "AI_LOCAL_MODEL_REVISION": "Q4_K_M-2024-07-23",
    }

    with pytest.raises(ConfigurationError) as error:
        AIGatewaySettings.from_environment({**valid, **environment})

    assert "secret" not in str(error.value)


def test_local_mode_builds_a_local_provider() -> None:
    settings = AIGatewaySettings.from_environment(
        {
            "AI_GATEWAY_MODE": "local",
            "AI_LOCAL_ENDPOINT": "http://llm.internal:8080",
            "AI_LOCAL_MODEL": "llama-3.1-8b-instruct",
            "AI_LOCAL_MODEL_REVISION": "Q4_K_M-2024-07-23",
            "AI_TIMEOUT_SECONDS": "45",
        }
    )

    health = build_ai_gateway(settings).health()

    assert (health.provider, health.locality, health.state) == ("local-llm", "local", "closed")
    assert settings.gateway.timeout_seconds == 45


# Core workflows stay usable


def test_an_unreachable_model_server_does_not_affect_the_application() -> None:
    unreachable = AIGateway(
        LocalModelProvider(endpoint="http://127.0.0.1:9", model="m", model_revision="r")
    )
    app = create_app(ai_gateway=unreachable)

    with TestClient(app) as client:
        assert client.get("/api/v1/system/health").status_code == 200

    result = app.state.ai_gateway.run(
        AIRequest(
            task="summarize_document",
            purpose="draft summary",
            inputs=(AIInput(reference="chunk:1", data_class="research_content", text="Text."),),
        )
    )
    assert isinstance(result, AIUnavailable)
    assert result.reason in {"provider_unavailable", "timeout"}


def test_application_starts_with_ai_disabled_by_default() -> None:
    app = create_app()

    assert app.state.ai_gateway.health().state == "disabled"


def test_compose_and_env_example_forward_every_ai_setting() -> None:
    """Compose passes only mapped variables into the API container (no ``env_file``)."""
    repository = Path(__file__).resolve().parents[2]
    compose = repository / "compose.yaml"
    if not compose.exists():
        pytest.skip("compose.yaml is outside this checkout (backend-only image)")
    from app.integrations import ai_settings

    read = set(re.findall(r'"(AI_[A-Z_]+)"', Path(ai_settings.__file__).read_text("utf-8")))
    api_service = re.search(r"(?ms)^  api:\n(.*?)(?=^  \S)", compose.read_text("utf-8"))
    assert api_service is not None
    forwarded = set(re.findall(r"(?m)^\s+(AI_[A-Z_]+):", api_service.group(1)))
    documented = set(
        re.findall(r"(?m)^(AI_[A-Z_]+)=", (repository / ".env.example").read_text("utf-8"))
    )

    assert read
    assert read - forwarded == set()
    assert read - documented == set()
