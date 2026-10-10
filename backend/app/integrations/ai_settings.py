"""Validated AI Gateway configuration.

``AI_GATEWAY_MODE`` is ``disabled`` by default. ``local`` needs a model server endpoint
and a pinned model name and revision, so every result can say exactly what produced it.
``cloud`` (RM-099) uses Google Gemini with ``AI_CLOUD_API_KEY``, under the temporary
demonstration egress approval in ``ai_policy``. No other setting can approve egress:
approvals are a reviewed code change. The API key is never logged or returned.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from app.integrations.ai_cloud import (
    DEFAULT_ENDPOINT,
    DEFAULT_MODEL,
    DEFAULT_REASONING_EFFORT,
    REASONING_EFFORTS,
    CloudModelProvider,
    ReasoningEffort,
    validate_cloud_endpoint,
)
from app.integrations.ai_gateway import AIGateway, GatewayConfiguration
from app.integrations.ai_local import LocalModelProvider, validate_endpoint
from app.integrations.ai_policy import DEMO_EGRESS_POLICY
from app.system.settings import ConfigurationError


@dataclass(frozen=True, slots=True)
class AIGatewaySettings:
    mode: Literal["disabled", "local", "cloud"] = "disabled"
    local_endpoint: str | None = None
    local_model: str | None = None
    local_model_revision: str | None = None
    gateway: GatewayConfiguration = GatewayConfiguration()
    cloud_endpoint: str = DEFAULT_ENDPOINT
    cloud_model: str = DEFAULT_MODEL
    cloud_reasoning_effort: ReasoningEffort = DEFAULT_REASONING_EFFORT
    # A secret: excluded from repr so it can't reach a log through this object.
    cloud_api_key: str | None = field(default=None, repr=False)

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "AIGatewaySettings":
        values = os.environ if environ is None else environ
        errors: list[str] = []

        def text(name: str) -> str | None:
            return values.get(name, "").strip() or None

        def number(name: str, default: float, minimum: float, maximum: float) -> float:
            raw = values.get(name, "").strip() or str(default)
            try:
                parsed = float(raw)
            except ValueError:
                errors.append(f"{name} must be a number")
                return default
            if not minimum <= parsed <= maximum:
                errors.append(f"{name} must be between {minimum:g} and {maximum:g}")
                return default
            return parsed

        def whole(name: str, default: int, minimum: int, maximum: int) -> int:
            raw = values.get(name, "").strip() or str(default)
            try:
                parsed = int(raw)
            except ValueError:
                errors.append(f"{name} must be a whole number")
                return default
            if not minimum <= parsed <= maximum:
                errors.append(f"{name} must be between {minimum} and {maximum}")
                return default
            return parsed

        mode = (text("AI_GATEWAY_MODE") or "disabled").lower()
        endpoint = text("AI_LOCAL_ENDPOINT")
        model = text("AI_LOCAL_MODEL")
        revision = text("AI_LOCAL_MODEL_REVISION")
        gateway = GatewayConfiguration(
            # A cloud model reasons before answering and is slower than an outage check needs.
            timeout_seconds=number("AI_TIMEOUT_SECONDS", 60 if mode == "cloud" else 30, 1, 600),
            max_attempts=whole("AI_MAX_ATTEMPTS", 2, 1, 5),
            circuit_failure_threshold=whole("AI_CIRCUIT_FAILURE_THRESHOLD", 3, 1, 100),
            circuit_reset_seconds=number("AI_CIRCUIT_RESET_SECONDS", 60, 1, 86_400),
            max_output_tokens=whole("AI_MAX_OUTPUT_TOKENS", 1024, 64, 32_768),
        )

        cloud_endpoint = text("AI_CLOUD_ENDPOINT") or DEFAULT_ENDPOINT
        cloud_model = text("AI_CLOUD_MODEL") or DEFAULT_MODEL
        cloud_key = text("AI_CLOUD_API_KEY")
        cloud_effort: ReasoningEffort = DEFAULT_REASONING_EFFORT
        if mode not in {"disabled", "local", "cloud"}:
            errors.append("AI_GATEWAY_MODE must be disabled, local or cloud")
        if mode == "cloud":
            if cloud_key is None:
                errors.append("AI_CLOUD_API_KEY is required when AI_GATEWAY_MODE is cloud")
            try:
                cloud_endpoint = validate_cloud_endpoint(cloud_endpoint)
            except ValueError as error:
                errors.append(f"AI_CLOUD_ENDPOINT {error}")
            if len(cloud_model) > 200:
                errors.append("AI_CLOUD_MODEL must name the model, in at most 200 characters")
            effort = (text("AI_CLOUD_REASONING_EFFORT") or DEFAULT_REASONING_EFFORT).lower()
            efforts: dict[str, ReasoningEffort] = {item: item for item in REASONING_EFFORTS}
            matched = efforts.get(effort)
            if matched is None:
                errors.append("AI_CLOUD_REASONING_EFFORT must be minimal, low, medium or high")
            else:
                cloud_effort = matched
        if mode == "local":
            if endpoint is None:
                errors.append("AI_LOCAL_ENDPOINT is required when AI_GATEWAY_MODE is local")
            else:
                try:
                    endpoint = validate_endpoint(endpoint)
                except ValueError as error:
                    errors.append(f"AI_LOCAL_ENDPOINT {error}")
            if model is None or len(model) > 200:
                errors.append("AI_LOCAL_MODEL must name the model, in at most 200 characters")
            if revision is None or len(revision) > 200:
                errors.append(
                    "AI_LOCAL_MODEL_REVISION must pin the model revision, in at most 200 characters"
                )
        if errors:
            raise ConfigurationError(
                "Invalid AI Gateway configuration:\n" + "\n".join(f"- {e}" for e in errors)
            )
        if mode == "local":
            return cls("local", endpoint, model, revision, gateway)
        if mode == "cloud":
            return cls(
                "cloud",
                gateway=gateway,
                cloud_endpoint=cloud_endpoint,
                cloud_model=cloud_model,
                cloud_reasoning_effort=cloud_effort,
                cloud_api_key=cloud_key,
            )
        return cls("disabled", gateway=gateway)


def build_ai_gateway(settings: AIGatewaySettings) -> AIGateway:
    if settings.mode == "cloud" and settings.cloud_api_key:
        # The demonstration approval applies only to this mode (policy section 4.2).
        provider = CloudModelProvider(
            api_key=settings.cloud_api_key,
            model=settings.cloud_model,
            endpoint=settings.cloud_endpoint,
            reasoning_effort=settings.cloud_reasoning_effort,
        )
        return AIGateway(provider, settings.gateway, policy=DEMO_EGRESS_POLICY)
    endpoint, model, revision = (
        settings.local_endpoint,
        settings.local_model,
        settings.local_model_revision,
    )
    if settings.mode == "disabled" or not (endpoint and model and revision):
        return AIGateway(None, settings.gateway)
    provider = LocalModelProvider(endpoint=endpoint, model=model, model_revision=revision)
    return AIGateway(provider, settings.gateway)
