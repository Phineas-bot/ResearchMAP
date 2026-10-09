"""External-provider egress policy for the AI Gateway.

Implements section 4 of ``docs/product/v1-implementation-policies.md``: content is denied
external egress by default, and a call to an external provider is allowed only when that
provider, task and data class are explicitly approved. Approvals live in code, so adding
one is a reviewed change rather than an environment setting.

Permitted external calls carry redacted text: personal identifiers are replaced with a
marker before anything leaves institutional infrastructure. Redaction errs towards
removing too much, such as a long digit run that is not a telephone number.
"""

import re
from dataclasses import dataclass

from app.integrations.ai_contract import (
    AI_TASKS,
    DATA_CLASSES,
    AIRequest,
    AITask,
    DataClass,
    ProviderLocality,
)


@dataclass(frozen=True, slots=True)
class EgressApproval:
    provider: str
    task: AITask
    data_class: DataClass


@dataclass(frozen=True, slots=True)
class EgressPolicy:
    version: str
    approvals: frozenset[EgressApproval]

    def permits(self, provider: str, request: AIRequest) -> bool:
        return all(
            EgressApproval(provider, request.task, item.data_class) in self.approvals
            for item in request.inputs
        )


# RM-001 approved no external provider, so V1 permits no external egress at all.
V1_EGRESS_POLICY = EgressPolicy(
    version="v1-implementation-policies-2026-09-21", approvals=frozenset()
)

# RM-099 (policy section 4.2, ADR-017): a temporary approval for demonstrating ResearchMAP
# on demonstration data. Google Gemini may receive every task and data class, but only
# when a deployment explicitly sets AI_GATEWAY_MODE=cloud; every other mode keeps
# V1_EGRESS_POLICY. Production use needs a fresh owner decision.
DEMO_PROVIDER = "gemini"
DEMO_EGRESS_POLICY = EgressPolicy(
    version="v1-implementation-policies-2026-10-08-demonstration",
    approvals=frozenset(
        EgressApproval(DEMO_PROVIDER, task, data_class)
        for task in AI_TASKS
        for data_class in DATA_CLASSES
    ),
)


@dataclass(frozen=True, slots=True)
class PreparedInput:
    reference: str
    data_class: DataClass
    text: str
    redactions: dict[str, int]


# Applied in order, so an ORCID iD is not mistaken for a telephone number.
_REDACTIONS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")),
    ("orcid", re.compile(r"\b\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b")),
    ("phone", re.compile(r"(?<![\w-])\+?\(?\d[\d ().-]{7,}\d(?![\w-])")),
)
_MINIMUM_PHONE_DIGITS = 9


def redact(text: str) -> tuple[str, dict[str, int]]:
    """Replace personal identifiers with ``[redacted:<kind>]`` and count them by kind."""
    counts: dict[str, int] = {}
    for kind, pattern in _REDACTIONS:

        def replace(match: re.Match[str], kind: str = kind) -> str:
            value = match.group(0)
            if kind == "phone" and sum(c.isdigit() for c in value) < _MINIMUM_PHONE_DIGITS:
                return value
            counts[kind] = counts.get(kind, 0) + 1
            return f"[redacted:{kind}]"

        text = pattern.sub(replace, text)
    return text, counts


def prepare_inputs(
    policy: EgressPolicy, *, provider: str, locality: ProviderLocality, request: AIRequest
) -> tuple[PreparedInput, ...] | None:
    """Return what may be sent to the provider, or ``None`` when egress is denied.

    A local provider runs on institutional infrastructure, so nothing leaves it and
    the text is sent unchanged. An external provider needs an approval for every input.
    """
    if locality == "local":
        return tuple(
            PreparedInput(item.reference, item.data_class, item.text, {}) for item in request.inputs
        )
    if not policy.permits(provider, request):
        return None
    prepared: list[PreparedInput] = []
    for item in request.inputs:
        text, counts = redact(item.text)
        prepared.append(PreparedInput(item.reference, item.data_class, text, counts))
    return tuple(prepared)
