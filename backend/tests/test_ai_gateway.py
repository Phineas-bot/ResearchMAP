"""The AI Gateway (RM-080): one provider-independent contract that never fails a caller.

Providers here are deterministic fakes. The local HTTP adapter has its own tests in
``test_ai_local_provider.py``.
"""

import ast
import hashlib
import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.integrations.public import (
    V1_EGRESS_POLICY,
    AIGateway,
    AIInput,
    AIProvenance,
    AIProviderError,
    AIRequest,
    AISucceeded,
    AIUnavailable,
    CallProvenance,
    ClassifyResearchAreaOutput,
    EgressApproval,
    EgressPolicy,
    GatewayConfiguration,
    ProviderCall,
    ProviderReply,
    SummarizeDocumentOutput,
)

SUMMARY = {
    "summary": "Occupancy sensors reduce heating waste in teaching buildings.",
    "source_references": ["submission_version:7f1c/chunk:1"],
}


def summary_request(*inputs: AIInput) -> AIRequest:
    return AIRequest(
        task="summarize_document",
        purpose="draft summary for the researcher to review",
        inputs=inputs
        or (
            AIInput(
                reference="submission_version:7f1c/chunk:1",
                data_class="research_content",
                text="We deployed occupancy sensors in four teaching buildings.",
            ),
        ),
    )


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 10, 2, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


@dataclass
class FakeProvider:
    """Replies with each scripted item in turn; an exception item is raised instead."""

    replies: list[object]
    name: str = "fake-local"
    locality: str = "local"
    adapter_version: str = "fake-v1"
    model: str = "fake-model"
    model_revision: str = "rev-1"
    calls: list[ProviderCall] = field(default_factory=list[ProviderCall])

    def complete(self, call: ProviderCall, timeout_seconds: float) -> ProviderReply:
        self.calls.append(call)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, BaseException):
            raise reply
        content = reply if isinstance(reply, str) else json.dumps(reply)
        return ProviderReply(content=content, model=self.model, model_revision=self.model_revision)


def gateway(
    provider: FakeProvider | None,
    *,
    policy: EgressPolicy = V1_EGRESS_POLICY,
    clock: Callable[[], datetime] | None = None,
    **configuration: Any,
) -> AIGateway:
    settings: dict[str, Any] = {"retry_backoff_seconds": 0.0, **configuration}
    return AIGateway(
        provider,  # type: ignore[arg-type]
        GatewayConfiguration(**settings),
        policy=policy,
        clock=clock or Clock(),
    )


# One application contract, independent of provider


def test_local_and_approved_external_providers_share_one_contract() -> None:
    request = AIRequest(
        task="summarize_document",
        purpose="public summary draft",
        inputs=(
            AIInput(
                reference="publication_record:91ab",
                data_class="public_record",
                text="An approved public abstract about campus occupancy sensors.",
            ),
        ),
    )
    reply = {**SUMMARY, "source_references": ["publication_record:91ab"]}
    local = FakeProvider([reply])
    external = FakeProvider([reply], name="cloud-llm", locality="external")
    approved = EgressPolicy(
        version="test-policy",
        approvals=frozenset({EgressApproval("cloud-llm", "summarize_document", "public_record")}),
    )

    results = [
        gateway(local).run(request),
        gateway(external, policy=approved).run(request),
    ]

    for result in results:
        assert isinstance(result, AISucceeded)
        assert isinstance(result.output, SummarizeDocumentOutput)
        assert result.output.summary == SUMMARY["summary"]
    providers = [
        result.provenance.provider for result in results if isinstance(result, AISucceeded)
    ]
    assert providers == ["fake-local", "cloud-llm"]
    # Both providers received the same structured call.
    assert local.calls[0].task == external.calls[0].task == "summarize_document"
    assert local.calls[0].output_schema == external.calls[0].output_schema


def test_successful_output_records_complete_provenance() -> None:
    clock = Clock()
    provider = FakeProvider([SUMMARY])
    ai = gateway(provider, clock=clock, temperature=0.0, max_output_tokens=512)
    request = summary_request()

    result = ai.run(request)

    assert isinstance(result, AISucceeded)
    provenance = result.provenance
    assert provenance.task == "summarize_document"
    assert provenance.purpose == "draft summary for the researcher to review"
    assert (provenance.provider, provenance.provider_locality) == ("fake-local", "local")
    assert provenance.adapter_version == "fake-v1"
    assert (provenance.model, provenance.model_revision) == ("fake-model", "rev-1")
    assert provenance.prompt_template_id == "summarize_document"
    assert provenance.prompt_template_version == 1
    template = provider.calls[0].instructions
    assert provenance.prompt_template_sha256 == hashlib.sha256(template.encode()).hexdigest()
    assert provenance.configuration["temperature"] == 0.0
    assert provenance.configuration["max_output_tokens"] == 512
    expected_configuration = hashlib.sha256(
        json.dumps(dict(provenance.configuration), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert provenance.configuration_sha256 == expected_configuration
    assert provenance.policy_version == V1_EGRESS_POLICY.version
    assert provenance.egress == "institutional"
    [source] = provenance.inputs
    assert source.reference == "submission_version:7f1c/chunk:1"
    assert source.data_class == "research_content"
    assert source.sent_sha256 == hashlib.sha256(request.inputs[0].text.encode()).hexdigest()
    assert source.redactions == {}
    assert (provenance.output_schema, provenance.output_schema_version) == (
        "SummarizeDocumentOutput",
        1,
    )
    canonical = json.dumps(SUMMARY, sort_keys=True, separators=(",", ":"))
    assert provenance.output_sha256 == hashlib.sha256(canonical.encode()).hexdigest()
    assert provenance.attempts == 1
    assert provenance.requested_at == provenance.completed_at == clock.now


def test_classification_output_is_validated_against_its_own_schema() -> None:
    provider = FakeProvider(
        [
            {
                "candidates": [
                    {
                        "label": "Building energy management",
                        "confidence": "inferred",
                        "source_references": ["submission_version:7f1c/chunk:1"],
                    }
                ]
            }
        ]
    )
    request = summary_request().model_copy(update={"task": "classify_research_area"})

    result = gateway(provider).run(request)

    assert isinstance(result, AISucceeded)
    assert isinstance(result.output, ClassifyResearchAreaOutput)
    assert result.output.candidates[0].confidence == "inferred"


# Disabled or unavailable providers produce a typed safe result


def test_disabled_gateway_returns_a_typed_unavailable_result() -> None:
    ai = AIGateway.disabled()

    result = ai.run(summary_request())

    assert isinstance(result, AIUnavailable)
    assert result.reason == "disabled"
    assert result.task == "summarize_document"
    assert result.attempts == 0
    # No provider was contacted, so there is no call to record.
    assert result.provenance is None
    assert ai.health().state == "disabled"


def test_timeouts_are_retried_then_reported_as_unavailable() -> None:
    provider = FakeProvider([AIProviderError("timeout")])

    result = gateway(provider, max_attempts=2).run(summary_request())

    assert isinstance(result, AIUnavailable)
    assert (result.reason, result.attempts) == ("timeout", 2)
    assert len(provider.calls) == 2


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (AIProviderError("timeout"), "timeout"),
        (RuntimeError("connection reset"), "provider_unavailable"),
        ("not json", "invalid_output"),
    ],
)
def test_a_failed_call_keeps_the_provenance_the_policy_requires(reply: object, reason: str) -> None:
    # Policy §4: every permitted call records provider, model/service version, policy
    # version, source references, purpose, time and result, whether or not it succeeds.
    clock = Clock()
    provider = FakeProvider([reply])
    request = summary_request()

    result = gateway(provider, clock=clock, max_attempts=2).run(request)

    assert isinstance(result, AIUnavailable)
    assert result.reason == reason
    provenance = result.provenance
    assert isinstance(provenance, CallProvenance)
    # A failed call produced no accepted output, so it records no output digest.
    assert not isinstance(provenance, AIProvenance)
    assert provenance.task == "summarize_document"
    assert provenance.purpose == request.purpose
    assert (provenance.provider, provenance.provider_locality) == ("fake-local", "local")
    assert provenance.adapter_version == "fake-v1"
    assert (provenance.model, provenance.model_revision) == ("fake-model", "rev-1")
    assert (provenance.prompt_template_id, provenance.prompt_template_version) == (
        "summarize_document",
        1,
    )
    instructions = provider.calls[0].instructions
    assert provenance.prompt_template_sha256 == hashlib.sha256(instructions.encode()).hexdigest()
    assert provenance.policy_version == V1_EGRESS_POLICY.version
    assert provenance.egress == "institutional"
    [source] = provenance.inputs
    assert source.reference == "submission_version:7f1c/chunk:1"
    assert source.sent_sha256 == hashlib.sha256(request.inputs[0].text.encode()).hexdigest()
    assert provenance.output_schema == "SummarizeDocumentOutput"
    assert provenance.attempts == result.attempts == len(provider.calls)
    assert provenance.requested_at == provenance.completed_at == result.occurred_at


def test_a_failed_approved_external_call_keeps_its_egress_record() -> None:
    provider = external_provider(AIProviderError("unavailable"))
    policy = EgressPolicy(
        version="test-policy",
        approvals=frozenset({EgressApproval("cloud-llm", "summarize_document", "public_record")}),
    )
    request = summary_request(
        AIInput(
            reference="publication_record:91ab",
            data_class="public_record",
            text="Write to ada.okafor@uni.example for the dataset.",
        )
    )

    result = gateway(provider, policy=policy, max_attempts=1).run(request)

    assert isinstance(result, AIUnavailable)
    assert result.provenance is not None
    assert (result.provenance.provider, result.provenance.egress) == (
        "cloud-llm",
        "approved_external",
    )
    assert result.provenance.policy_version == "test-policy"
    [source] = result.provenance.inputs
    assert source.redactions == {"email": 1}
    assert source.sent_sha256 == (
        hashlib.sha256(provider.calls[0].inputs[0].text.encode()).hexdigest()
    )


def test_a_transient_failure_is_retried_to_success() -> None:
    provider = FakeProvider([AIProviderError("unavailable"), SUMMARY])

    result = gateway(provider, max_attempts=2).run(summary_request())

    assert isinstance(result, AISucceeded)
    assert result.provenance.attempts == 2


def test_unexpected_provider_errors_are_isolated_and_redacted() -> None:
    provider = FakeProvider([RuntimeError("api_key=sk-secret leaked in provider message")])

    result = gateway(provider, max_attempts=1).run(summary_request())

    assert isinstance(result, AIUnavailable)
    assert result.reason == "provider_unavailable"
    assert "sk-secret" not in repr(result)
    assert "sk-secret" not in repr(gateway(provider).health())


def test_a_hung_provider_is_abandoned_at_the_timeout() -> None:
    release = threading.Event()

    class HungProvider(FakeProvider):
        def complete(self, call: ProviderCall, timeout_seconds: float) -> ProviderReply:
            release.wait(5)
            return super().complete(call, timeout_seconds)

    provider = HungProvider([SUMMARY])
    started = time.monotonic()
    try:
        result = gateway(provider, timeout_seconds=0.2, max_attempts=1).run(summary_request())
    finally:
        release.set()

    assert time.monotonic() - started < 2
    assert isinstance(result, AIUnavailable)
    assert result.reason == "timeout"


def test_repeated_failure_opens_the_circuit_until_the_reset_period() -> None:
    clock = Clock()
    provider = FakeProvider([AIProviderError("unavailable")])
    ai = gateway(
        provider,
        clock=clock,
        max_attempts=1,
        circuit_failure_threshold=2,
        circuit_reset_seconds=60,
    )

    assert [ai.run(summary_request()).reason for _ in range(2)] == [  # type: ignore[union-attr]
        "provider_unavailable",
        "provider_unavailable",
    ]
    blocked = ai.run(summary_request())

    assert isinstance(blocked, AIUnavailable)
    assert blocked.reason == "circuit_open"
    assert blocked.attempts == 0
    assert blocked.provenance is None
    assert len(provider.calls) == 2
    health = ai.health()
    assert (health.state, health.consecutive_failures) == ("open", 2)
    assert health.last_failure_reason == "provider_unavailable"

    clock.advance(61)
    provider.replies = [SUMMARY]
    recovered = ai.run(summary_request())

    assert isinstance(recovered, AISucceeded)
    assert ai.health().state == "closed"
    assert ai.health().last_success_at == clock.now


def test_a_failed_trial_after_the_reset_period_reopens_the_circuit() -> None:
    clock = Clock()
    provider = FakeProvider([AIProviderError("unavailable")])
    ai = gateway(
        provider, clock=clock, max_attempts=1, circuit_failure_threshold=1, circuit_reset_seconds=60
    )
    ai.run(summary_request())
    clock.advance(61)

    trial = ai.run(summary_request())
    after = ai.run(summary_request())

    assert trial.reason == "provider_unavailable"  # type: ignore[union-attr]
    assert after.reason == "circuit_open"  # type: ignore[union-attr]
    assert len(provider.calls) == 2


# Malformed or schema-invalid output is rejected


@pytest.mark.parametrize(
    "reply",
    [
        "Here is your summary: sensors are great.",
        "{not json",
        json.dumps({"summary": "", "source_references": ["submission_version:7f1c/chunk:1"]}),
        json.dumps({"summary": "Fine.", "source_references": []}),
        json.dumps({"summary": 42, "source_references": ["submission_version:7f1c/chunk:1"]}),
        # A model may not smuggle a decision into an advisory result.
        json.dumps({**SUMMARY, "decision": "approved"}),
        json.dumps({**SUMMARY, "plagiarised": True}),
        # References must name inputs the gateway actually supplied.
        json.dumps({**SUMMARY, "source_references": ["submission_version:other/chunk:9"]}),
        json.dumps({"summary": "x" * 70_000, "source_references": SUMMARY["source_references"]}),
    ],
    ids=[
        "prose",
        "broken-json",
        "empty-summary",
        "no-references",
        "wrong-type",
        "decision-field",
        "integrity-verdict",
        "unknown-reference",
        "oversized",
    ],
)
def test_malformed_or_schema_invalid_output_is_rejected(reply: str) -> None:
    provider = FakeProvider([reply])
    ai = gateway(provider)

    result = ai.run(summary_request())

    assert isinstance(result, AIUnavailable)
    assert result.reason == "invalid_output"
    # Rejected output is discarded, never echoed back to the caller.
    assert "approved" not in repr(result)
    assert ai.health().last_failure_reason == "invalid_output"


def test_metadata_candidates_distinguish_found_from_not_found() -> None:
    reference = "submission_version:7f1c/chunk:1"
    valid = {
        "candidates": [
            {
                "field": "title",
                "outcome": "found",
                "value": "Occupancy-aware heating",
                "confidence": "explicit",
                "source_references": [reference],
            },
            {
                "field": "keywords",
                "outcome": "not_found",
                "value": None,
                "confidence": "uncertain",
                "source_references": [],
            },
        ]
    }
    found_without_value = {
        "candidates": [{**valid["candidates"][0], "value": None}]  # type: ignore[dict-item]
    }
    unsupported_field = {
        "candidates": [{**valid["candidates"][0], "field": "supervisor"}]  # type: ignore[dict-item]
    }
    request = summary_request().model_copy(update={"task": "extract_semantic_metadata"})

    assert isinstance(gateway(FakeProvider([valid])).run(request), AISucceeded)
    for invalid in (found_without_value, unsupported_field):
        result = gateway(FakeProvider([invalid])).run(request)
        assert isinstance(result, AIUnavailable)
        assert result.reason == "invalid_output"


def test_requests_are_validated_before_any_provider_call() -> None:
    with pytest.raises(ValueError):
        AIRequest(task="summarize_document", purpose="x", inputs=())
    with pytest.raises(ValueError):
        AIRequest(task="approve_proposal", purpose="x", inputs=summary_request().inputs)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        AIInput(reference="no reference format", data_class="research_content", text="x")
    with pytest.raises(ValueError):
        AIInput(reference="chunk:1", data_class="secret_class", text="x")  # type: ignore[arg-type]
    duplicate = summary_request().inputs[0]
    with pytest.raises(ValueError):
        AIRequest(task="summarize_document", purpose="x", inputs=(duplicate, duplicate))


# Egress follows the approved V1 policy


def external_provider(*replies: object) -> FakeProvider:
    return FakeProvider(list(replies) or [SUMMARY], name="cloud-llm", locality="external")


def test_v1_policy_denies_all_external_egress_by_default() -> None:
    assert V1_EGRESS_POLICY.approvals == frozenset()
    for data_class in ("public_record", "internal_metadata", "research_content", "personal_data"):
        provider = external_provider()
        request = summary_request(
            AIInput(reference="source:1", data_class=data_class, text="Any content.")  # type: ignore[arg-type]
        )

        result = gateway(provider).run(request)

        assert isinstance(result, AIUnavailable)
        assert result.reason == "egress_denied"
        assert result.provenance is None
        assert provider.calls == []


def test_every_data_class_in_a_request_must_be_approved() -> None:
    provider = external_provider()
    policy = EgressPolicy(
        version="test-policy",
        approvals=frozenset({EgressApproval("cloud-llm", "summarize_document", "public_record")}),
    )
    request = summary_request(
        AIInput(reference="publication_record:91ab", data_class="public_record", text="Public."),
        AIInput(reference="submission_version:7f1c", data_class="research_content", text="Draft."),
    )

    result = gateway(provider, policy=policy).run(request)

    assert isinstance(result, AIUnavailable)
    assert result.reason == "egress_denied"
    assert provider.calls == []


def test_approval_is_specific_to_provider_and_task() -> None:
    policy = EgressPolicy(
        version="test-policy",
        approvals=frozenset(
            {EgressApproval("cloud-llm", "classify_research_area", "public_record")}
        ),
    )
    request = summary_request(
        AIInput(reference="publication_record:91ab", data_class="public_record", text="Public.")
    )
    other_provider = FakeProvider([SUMMARY], name="other-cloud", locality="external")

    for provider in (external_provider(), other_provider):
        result = gateway(provider, policy=policy).run(request)
        assert isinstance(result, AIUnavailable)
        assert result.reason == "egress_denied"
        assert result.provenance is None
        assert provider.calls == []


def test_approved_external_calls_redact_personal_identifiers() -> None:
    text = (
        "Contact Dr. Ada Okafor at ada.okafor@uni.example or +234 803 555 0199. "
        "ORCID 0000-0002-1825-0097. The study ran 2019-2023 in 4 buildings."
    )
    provider = external_provider(
        {"summary": "A sensor study.", "source_references": ["publication_record:91ab"]}
    )
    policy = EgressPolicy(
        version="test-policy",
        approvals=frozenset({EgressApproval("cloud-llm", "summarize_document", "public_record")}),
    )
    request = summary_request(
        AIInput(reference="publication_record:91ab", data_class="public_record", text=text)
    )

    result = gateway(provider, policy=policy).run(request)

    sent = provider.calls[0].inputs[0].text
    assert "ada.okafor@uni.example" not in sent
    assert "803 555 0199" not in sent
    assert "0000-0002-1825-0097" not in sent
    assert "[redacted:email]" in sent
    assert "[redacted:phone]" in sent
    assert "[redacted:orcid]" in sent
    # Research facts that are not personal identifiers still reach the provider.
    assert "2019-2023 in 4 buildings" in sent
    assert isinstance(result, AISucceeded)
    assert result.provenance.egress == "approved_external"
    assert result.provenance.policy_version == "test-policy"
    [source] = result.provenance.inputs
    assert source.redactions == {"email": 1, "phone": 1, "orcid": 1}
    assert source.sent_sha256 == hashlib.sha256(sent.encode()).hexdigest()


def test_local_providers_receive_content_without_egress_redaction() -> None:
    text = "Contact ada.okafor@uni.example about the dataset."
    provider = FakeProvider([SUMMARY])

    gateway(provider).run(
        summary_request(
            AIInput(
                reference="submission_version:7f1c/chunk:1",
                data_class="research_content",
                text=text,
            )
        )
    )

    assert provider.calls[0].inputs[0].text == text


# The gateway cannot write authoritative academic state


def test_ai_gateway_code_has_no_route_to_authoritative_state() -> None:
    integrations = Path(__file__).resolve().parents[1] / "app" / "integrations"
    gateway_modules = sorted(integrations.glob("ai_*.py"))
    assert gateway_modules

    for module in gateway_modules:
        tree = ast.parse(module.read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        for name in imported:
            assert not name.startswith("sqlalchemy"), f"{module.name} imports {name}"
            if name.startswith("app."):
                assert name.startswith(("app.integrations.ai_", "app.system.settings")), (
                    f"{module.name} imports {name}"
                )
