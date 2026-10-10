"""The AI Gateway: one contract over replaceable providers (RM-080).

``AIGateway.run`` always returns an ``AIResult``. Disabled mode, denied egress, an open
circuit, a timeout, a provider failure and invalid output each become ``AIUnavailable``
with a stable reason, so a caller can degrade without failing its own workflow.

The gateway has no database access: it returns advisory output and its provenance, and
the calling module decides what to store and which person must review it.
"""

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import asdict, dataclass, fields
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from pydantic import BaseModel, ValidationError

from app.integrations.ai_contract import (
    MAX_REPLY_CHARACTERS,
    OUTPUT_SCHEMAS,
    AIProvenance,
    AIProvider,
    AIProviderError,
    AIRequest,
    AIResult,
    AISucceeded,
    AIUnavailable,
    CallProvenance,
    InputProvenance,
    ProviderCall,
    ProviderInput,
    ProviderReply,
    UnavailableReason,
)
from app.integrations.ai_policy import V1_EGRESS_POLICY, EgressPolicy, prepare_inputs
from app.integrations.ai_prompts import PROMPT_TEMPLATES

LOGGER = logging.getLogger(__name__)

Clock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class GatewayConfiguration:
    timeout_seconds: float = 30.0
    max_attempts: int = 2
    retry_backoff_seconds: float = 0.5
    circuit_failure_threshold: int = 3
    circuit_reset_seconds: float = 60.0
    temperature: float = 0.0
    max_output_tokens: int = 1024

    def __post_init__(self) -> None:
        if not 0 < self.timeout_seconds <= 600:
            raise ValueError("timeout_seconds must be greater than 0 and at most 600")
        if not 1 <= self.max_attempts <= 5:
            raise ValueError("max_attempts must be between 1 and 5")
        if not 0 <= self.retry_backoff_seconds <= 10:
            raise ValueError("retry_backoff_seconds must be between 0 and 10")
        if not 1 <= self.circuit_failure_threshold <= 100:
            raise ValueError("circuit_failure_threshold must be between 1 and 100")
        if not 0 < self.circuit_reset_seconds <= 86_400:
            raise ValueError("circuit_reset_seconds must be greater than 0 and at most 86400")
        if not 0 <= self.temperature <= 2:
            raise ValueError("temperature must be between 0 and 2")
        if not 1 <= self.max_output_tokens <= 32_768:
            raise ValueError("max_output_tokens must be between 1 and 32768")

    def as_record(self) -> dict[str, float | int]:
        return asdict(self)


HealthState = Literal["disabled", "closed", "open", "half_open"]


@dataclass(frozen=True, slots=True)
class ProviderHealth:
    provider: str | None
    locality: str | None
    model: str | None
    state: HealthState
    consecutive_failures: int
    last_success_at: datetime | None
    last_failure_at: datetime | None
    last_failure_reason: UnavailableReason | None
    # The configured revision, so callers can tell when earlier output is out of date.
    model_revision: str | None = None


class _Circuit:
    """Consecutive failed calls open the circuit; after the reset period one call may try."""

    def __init__(self, threshold: int, reset_seconds: float, clock: Clock) -> None:
        self._threshold = threshold
        self._reset = timedelta(seconds=reset_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._opened_at: datetime | None = None
        self.failures = 0
        self.last_success_at: datetime | None = None
        self.last_failure_at: datetime | None = None
        self.last_failure_reason: UnavailableReason | None = None

    def state(self) -> HealthState:
        with self._lock:
            return self._state()

    def _state(self) -> HealthState:
        if self._opened_at is None:
            return "closed"
        if self._clock() >= self._opened_at + self._reset:
            return "half_open"
        return "open"

    def allow(self) -> bool:
        with self._lock:
            return self._state() != "open"

    def succeeded(self) -> None:
        with self._lock:
            self.failures = 0
            self._opened_at = None
            self.last_success_at = self._clock()

    def failed(self, reason: UnavailableReason, *, counts: bool) -> None:
        with self._lock:
            now = self._clock()
            self.last_failure_at = now
            self.last_failure_reason = reason
            if not counts:
                return
            self.failures += 1
            if self._opened_at is not None or self.failures >= self._threshold:
                self._opened_at = now


def _canonical_sha256(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _cited(value: object) -> set[str]:
    """Every reference an output cites, wherever its schema puts them."""
    found: set[str] = set()
    if isinstance(value, dict):
        for key, item in cast(dict[str, object], value).items():
            if key == "source_references":
                found.update(str(reference) for reference in cast(list[object], item))
            else:
                found |= _cited(item)
    elif isinstance(value, list):
        for item in cast(list[object], value):
            found |= _cited(item)
    return found


class AIGateway:
    def __init__(
        self,
        provider: AIProvider | None,
        configuration: GatewayConfiguration | None = None,
        *,
        policy: EgressPolicy = V1_EGRESS_POLICY,
        clock: Clock = _utc_now,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._provider = provider
        self._configuration = configuration or GatewayConfiguration()
        self._policy = policy
        self._clock = clock
        self._sleep = sleep
        self._circuit = _Circuit(
            self._configuration.circuit_failure_threshold,
            self._configuration.circuit_reset_seconds,
            clock,
        )
        # Provider calls run here so a hung provider cannot hold the caller past the timeout.
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ai-gateway")

    @classmethod
    def disabled(cls) -> "AIGateway":
        return cls(None)

    @property
    def policy_version(self) -> str:
        return self._policy.version

    @property
    def configuration(self) -> GatewayConfiguration:
        return self._configuration

    def health(self) -> ProviderHealth:
        provider = self._provider
        return ProviderHealth(
            provider=None if provider is None else provider.name,
            locality=None if provider is None else provider.locality,
            model=None if provider is None else provider.model,
            model_revision=None if provider is None else provider.model_revision,
            state="disabled" if provider is None else self._circuit.state(),
            consecutive_failures=self._circuit.failures,
            last_success_at=self._circuit.last_success_at,
            last_failure_at=self._circuit.last_failure_at,
            last_failure_reason=self._circuit.last_failure_reason,
        )

    def run(self, request: AIRequest) -> AIResult:
        requested_at = self._clock()
        provider = self._provider
        if provider is None:
            return self._unavailable(request, "disabled", attempts=0)

        prepared = prepare_inputs(
            self._policy, provider=provider.name, locality=provider.locality, request=request
        )
        if prepared is None:
            return self._unavailable(request, "egress_denied", attempts=0)
        if not self._circuit.allow():
            return self._unavailable(request, "circuit_open", attempts=0)

        template = PROMPT_TEMPLATES[request.task]
        schema = OUTPUT_SCHEMAS[request.task]
        configuration = self._configuration
        call = ProviderCall(
            task=request.task,
            instructions=template.text,
            inputs=tuple(ProviderInput(item.reference, item.text) for item in prepared),
            output_schema=schema.model.model_json_schema(),
            temperature=configuration.temperature,
            max_output_tokens=configuration.max_output_tokens,
        )

        reply: ProviderReply | None = None
        failure: UnavailableReason = "provider_unavailable"
        last_error: AIProviderError | None = None
        attempts = 0
        while attempts < configuration.max_attempts:
            if attempts:
                self._sleep(configuration.retry_backoff_seconds * attempts)
            attempts += 1
            try:
                reply = self._call(provider, call)
                break
            except AIProviderError as error:
                failure = "timeout" if error.kind == "timeout" else "provider_unavailable"
                last_error = error
            except Exception:
                # Isolation: an adapter bug or unexpected provider error is one more outage,
                # and its message, which may hold provider or secret text, is discarded.
                failure = "provider_unavailable"
                last_error = None
        record = configuration.as_record()
        # The provider was contacted, so this call is recorded whatever its result.
        called = CallProvenance(
            task=request.task,
            purpose=request.purpose,
            provider=provider.name,
            provider_locality=provider.locality,
            adapter_version=provider.adapter_version,
            model=provider.model if reply is None else reply.model,
            model_revision=provider.model_revision if reply is None else reply.model_revision,
            prompt_template_id=template.id,
            prompt_template_version=template.version,
            prompt_template_sha256=template.sha256,
            configuration=record,
            configuration_sha256=_canonical_sha256(record),
            policy_version=self._policy.version,
            egress="institutional" if provider.locality == "local" else "approved_external",
            inputs=tuple(
                InputProvenance(
                    reference=item.reference,
                    data_class=item.data_class,
                    sent_sha256=hashlib.sha256(item.text.encode()).hexdigest(),
                    redactions=dict(item.redactions),
                )
                for item in prepared
            ),
            output_schema=schema.name,
            output_schema_version=schema.version,
            attempts=attempts,
            requested_at=requested_at,
            completed_at=self._clock(),
        )
        if reply is None:
            self._circuit.failed(failure, counts=True)
            return self._unavailable(
                request, failure, attempts=attempts, provenance=called, error=last_error
            )

        output = self._validate(request, reply.content)
        if output is None:
            # The provider answered, so it is reachable: invalid output is reported in
            # health but does not open the circuit.
            self._circuit.failed("invalid_output", counts=False)
            return self._unavailable(
                request, "invalid_output", attempts=attempts, provenance=called
            )

        self._circuit.succeeded()
        provenance = AIProvenance(
            **{item.name: getattr(called, item.name) for item in fields(called)},
            output_sha256=_canonical_sha256(output.model_dump(mode="json")),
        )
        self._log(request, provider.name, "succeeded", attempts)
        return AISucceeded(task=request.task, output=output, provenance=provenance)

    def _call(self, provider: AIProvider, call: ProviderCall) -> ProviderReply:
        timeout = self._configuration.timeout_seconds
        future: Future[ProviderReply] = self._executor.submit(provider.complete, call, timeout)
        try:
            return future.result(timeout=timeout)
        except FutureTimeout as error:
            future.cancel()
            raise AIProviderError("timeout") from error

    def _validate(self, request: AIRequest, content: object) -> BaseModel | None:
        if not isinstance(content, str) or len(content) > MAX_REPLY_CHARACTERS:
            return None
        try:
            output = OUTPUT_SCHEMAS[request.task].model.model_validate_json(content)
        except ValidationError:
            return None
        supplied = {item.reference for item in request.inputs}
        if not _cited(output.model_dump(mode="json")) <= supplied:
            return None
        return output

    def _unavailable(
        self,
        request: AIRequest,
        reason: UnavailableReason,
        *,
        attempts: int,
        provenance: CallProvenance | None = None,
        error: AIProviderError | None = None,
    ) -> AIUnavailable:
        provider = None if self._provider is None else self._provider.name
        self._log(request, provider, reason, attempts, error)
        return AIUnavailable(
            task=request.task,
            reason=reason,
            provider=provider,
            policy_version=self._policy.version,
            attempts=attempts,
            occurred_at=self._clock() if provenance is None else provenance.completed_at,
            provenance=provenance,
        )

    def _log(
        self,
        request: AIRequest,
        provider: str | None,
        outcome: str,
        attempts: int,
        error: AIProviderError | None = None,
    ) -> None:
        # Codes and references only: never input text, prompts or provider output.
        extra: dict[str, object] = {
            "ai_task": request.task,
            "ai_provider": provider,
            "ai_outcome": outcome,
            "ai_attempts": attempts,
            "ai_input_references": [item.reference for item in request.inputs],
        }
        if error is not None and error.cause is not None:
            # The last attempt's fixed cause code and HTTP status, never provider text.
            extra["ai_failure_cause"] = error.cause
            extra["ai_failure_http_status"] = error.http_status
        LOGGER.info("ai gateway call", extra=extra)
