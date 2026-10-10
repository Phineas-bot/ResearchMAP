"""The Gemini cloud adapter, cloud mode and its temporary demonstration egress (RM-099)."""

import json
import logging
from typing import Any
from urllib.request import Request

import pytest

from app.integrations.ai_local import LocalHttpResponse
from app.integrations.public import (
    DEMO_EGRESS_POLICY,
    V1_EGRESS_POLICY,
    AIGateway,
    AIGatewaySettings,
    AIInput,
    AIProviderError,
    AIRequest,
    AISucceeded,
    AIUnavailable,
    CloudModelProvider,
    ProviderCall,
    ProviderInput,
    build_ai_gateway,
)
from app.system.settings import ConfigurationError

KEY = "AIzaSy-test-secret-key-000000000000000"
REFERENCE = "submission_version:7f1c/chunk:1"
CALL = ProviderCall(
    task="summarize_document",
    instructions="Summarise.",
    inputs=(ProviderInput(REFERENCE, "Sensor study text."),),
    output_schema={"type": "object"},
    temperature=0.0,
    max_output_tokens=256,
)
CONTENT = json.dumps({"summary": "A sensor study.", "source_references": [REFERENCE]})


def completion(content: Any = CONTENT, model: str = "gemini-3.8-flash") -> bytes:
    return json.dumps(
        {"model": model, "choices": [{"message": {"role": "assistant", "content": content}}]}
    ).encode()


def sent_body(sent: Request) -> Any:
    assert isinstance(sent.data, bytes)
    return json.loads(sent.data)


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


def cloud(transport: Transport) -> CloudModelProvider:
    return CloudModelProvider(api_key=KEY, request=transport)


def request(text: str = "Sensor study text.", data_class: Any = "research_content") -> AIRequest:
    return AIRequest(
        task="summarize_document",
        purpose="demonstration summary",
        inputs=(AIInput(reference=REFERENCE, data_class=data_class, text=text),),
    )


def test_adapter_calls_gemini_with_the_key_only_in_the_authorization_header() -> None:
    transport = Transport(LocalHttpResponse(200, completion()))

    reply = cloud(transport).complete(CALL, 20)

    sent, timeout = transport.requests[0]
    assert sent.full_url == (
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    )
    assert sent.get_header("Authorization") == f"Bearer {KEY}"
    body = sent_body(sent)
    assert body["model"] == "gemini-3.8-flash"
    assert body["response_format"] == {"type": "json_object"}
    assert body["reasoning_effort"] == "low"
    assert KEY not in json.dumps(body)
    assert timeout == 20
    assert (reply.model, reply.model_revision) == (
        "gemini-3.8-flash",
        "provider-managed; reasoning_effort=low",
    )
    assert KEY not in repr(cloud(transport))


@pytest.mark.parametrize(
    ("outcome", "cause", "status"),
    [
        (LocalHttpResponse(429, b""), "http_status", 429),
        # A retired or unknown model.
        (LocalHttpResponse(404, b""), "http_status", 404),
        (LocalHttpResponse(200, b"not json"), "malformed_reply", None),
        # Reasoning used the whole output budget, so no answer came back.
        (LocalHttpResponse(200, completion(content=None)), "empty_reply", None),
        (AIProviderError("timeout"), None, None),
    ],
)
def test_quota_limits_and_bad_replies_are_classified_provider_failures(
    outcome: LocalHttpResponse | BaseException, cause: str | None, status: int | None
) -> None:
    with pytest.raises(AIProviderError) as error:
        cloud(Transport(outcome)).complete(CALL, 20)
    assert (error.value.cause, error.value.http_status) == (cause, status)


def test_a_rejected_call_logs_its_cause_and_status_but_no_provider_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    echoed = f"quota exceeded for {KEY}".encode()
    gateway = AIGateway(
        cloud(Transport(LocalHttpResponse(429, echoed), LocalHttpResponse(429, echoed))),
        policy=DEMO_EGRESS_POLICY,
    )

    gateway.run(request())

    [record] = [item for item in caplog.records if item.getMessage() == "ai gateway call"]
    assert vars(record)["ai_failure_cause"] == "http_status"
    assert vars(record)["ai_failure_http_status"] == 429
    assert KEY not in caplog.text
    assert "quota exceeded" not in caplog.text


def test_cloud_gateway_runs_every_data_class_under_the_demonstration_policy(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    transport = Transport(*(LocalHttpResponse(200, completion()) for _ in range(4)))
    gateway = AIGateway(cloud(transport), policy=DEMO_EGRESS_POLICY)

    results = [
        gateway.run(request("Contact rui@researchmap.test about the study.", data_class))
        for data_class in (
            "public_record",
            "internal_metadata",
            "research_content",
            "personal_data",
        )
    ]

    assert all(isinstance(result, AISucceeded) for result in results)
    first = results[0]
    assert isinstance(first, AISucceeded)
    assert first.provenance.provider == "gemini"
    assert first.provenance.egress == "approved_external"
    assert first.provenance.policy_version == DEMO_EGRESS_POLICY.version
    # Personal identifiers are still redacted before anything leaves.
    sent = sent_body(transport.requests[0][0])
    assert "rui@researchmap.test" not in json.dumps(sent)
    assert first.provenance.inputs[0].redactions == {"email": 1}
    assert KEY not in caplog.text
    assert KEY not in repr(first.provenance)


def test_without_the_demonstration_policy_nothing_reaches_the_cloud() -> None:
    transport = Transport()
    gateway = AIGateway(cloud(transport), policy=V1_EGRESS_POLICY)

    result = gateway.run(request())

    assert isinstance(result, AIUnavailable)
    assert result.reason == "egress_denied"
    assert transport.requests == []


def test_a_quota_failure_degrades_to_unavailable() -> None:
    gateway = AIGateway(
        cloud(Transport(LocalHttpResponse(429, b""), LocalHttpResponse(429, b""))),
        policy=DEMO_EGRESS_POLICY,
    )

    result = gateway.run(request())

    assert isinstance(result, AIUnavailable)
    assert result.reason == "provider_unavailable"


# Configuration


def test_cloud_mode_builds_gemini_with_the_demonstration_policy() -> None:
    settings = AIGatewaySettings.from_environment(
        {"AI_GATEWAY_MODE": "cloud", "AI_CLOUD_API_KEY": KEY}
    )

    gateway = build_ai_gateway(settings)
    health = gateway.health()

    assert (health.provider, health.locality, health.model) == (
        "gemini",
        "external",
        "gemini-3.8-flash",
    )
    assert gateway.policy_version == DEMO_EGRESS_POLICY.version
    assert gateway.configuration.timeout_seconds == 60
    assert KEY not in repr(settings)


def test_cloud_reasoning_effort_and_timeout_can_be_set() -> None:
    settings = AIGatewaySettings.from_environment(
        {
            "AI_GATEWAY_MODE": "cloud",
            "AI_CLOUD_API_KEY": KEY,
            "AI_CLOUD_REASONING_EFFORT": "High",
            "AI_TIMEOUT_SECONDS": "90",
        }
    )

    health = build_ai_gateway(settings).health()

    assert settings.cloud_reasoning_effort == "high"
    assert settings.gateway.timeout_seconds == 90
    assert health.model_revision == "provider-managed; reasoning_effort=high"


def test_other_modes_keep_the_no_egress_policy() -> None:
    for environment in (
        {},
        {
            "AI_GATEWAY_MODE": "local",
            "AI_LOCAL_ENDPOINT": "http://llm.internal:8080",
            "AI_LOCAL_MODEL": "m",
            "AI_LOCAL_MODEL_REVISION": "r",
            "AI_CLOUD_API_KEY": KEY,
        },
    ):
        gateway = build_ai_gateway(AIGatewaySettings.from_environment(environment))
        assert gateway.policy_version == V1_EGRESS_POLICY.version


@pytest.mark.parametrize(
    ("environment", "message"),
    [
        ({"AI_GATEWAY_MODE": "cloud"}, "AI_CLOUD_API_KEY is required"),
        (
            {
                "AI_GATEWAY_MODE": "cloud",
                "AI_CLOUD_API_KEY": KEY,
                "AI_CLOUD_ENDPOINT": "http://generativelanguage.googleapis.com/v1beta/openai",
            },
            "AI_CLOUD_ENDPOINT must be an https base URL",
        ),
        (
            {
                "AI_GATEWAY_MODE": "cloud",
                "AI_CLOUD_API_KEY": KEY,
                "AI_CLOUD_REASONING_EFFORT": "none",
            },
            "AI_CLOUD_REASONING_EFFORT must be minimal, low, medium or high",
        ),
        ({"AI_GATEWAY_MODE": "remote"}, "must be disabled, local or cloud"),
    ],
)
def test_cloud_configuration_is_checked_without_echoing_the_key(
    environment: dict[str, str], message: str
) -> None:
    with pytest.raises(ConfigurationError) as error:
        AIGatewaySettings.from_environment(environment)
    assert message in str(error.value)
    assert KEY not in str(error.value)
