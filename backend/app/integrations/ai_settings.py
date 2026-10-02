"""Validated AI Gateway configuration.

``AI_GATEWAY_MODE`` is ``disabled`` by default. ``local`` needs a model server endpoint
and a pinned model name and revision, so every result can say exactly what produced it.
No setting can approve external egress: approvals are a reviewed code change in
``ai_policy``.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from app.integrations.ai_gateway import AIGateway, GatewayConfiguration
from app.integrations.ai_local import LocalModelProvider, validate_endpoint
from app.system.settings import ConfigurationError


@dataclass(frozen=True, slots=True)
class AIGatewaySettings:
    mode: Literal["disabled", "local"] = "disabled"
    local_endpoint: str | None = None
    local_model: str | None = None
    local_model_revision: str | None = None
    gateway: GatewayConfiguration = GatewayConfiguration()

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
            timeout_seconds=number("AI_TIMEOUT_SECONDS", 30, 1, 600),
            max_attempts=whole("AI_MAX_ATTEMPTS", 2, 1, 5),
            circuit_failure_threshold=whole("AI_CIRCUIT_FAILURE_THRESHOLD", 3, 1, 100),
            circuit_reset_seconds=number("AI_CIRCUIT_RESET_SECONDS", 60, 1, 86_400),
            max_output_tokens=whole("AI_MAX_OUTPUT_TOKENS", 1024, 64, 32_768),
        )

        if mode not in {"disabled", "local"}:
            errors.append("AI_GATEWAY_MODE must be disabled or local")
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
        return cls("disabled", gateway=gateway)


def build_ai_gateway(settings: AIGatewaySettings) -> AIGateway:
    endpoint, model, revision = (
        settings.local_endpoint,
        settings.local_model,
        settings.local_model_revision,
    )
    if settings.mode == "disabled" or not (endpoint and model and revision):
        return AIGateway(None, settings.gateway)
    provider = LocalModelProvider(endpoint=endpoint, model=model, model_revision=revision)
    return AIGateway(provider, settings.gateway)
