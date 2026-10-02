"""Failures and request context shared by collaboration requests and recognition (RM-061)."""

from typing import Any, Literal
from uuid import UUID, uuid4

from app.identity.public import Principal
from app.system.observability import current_correlation_id

RuleKind = Literal["not_found", "forbidden", "conflict", "invalid"]


class EngagementRuleError(Exception):
    """A domain failure whose code and message are safe to show to the caller."""

    def __init__(
        self,
        kind: RuleKind,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.code = code
        self.message = message
        self.details = details or {}


def not_found() -> EngagementRuleError:
    """The answer for anything the caller may not see, identical to a missing record."""
    return EngagementRuleError("not_found", "not_found", "Resource not found.")


def idempotency_key_reused() -> EngagementRuleError:
    return EngagementRuleError(
        "conflict",
        "idempotency_key_reused",
        "This idempotency key was already used for a different request.",
    )


def field_error(code: str, field: str, message: str) -> EngagementRuleError:
    return EngagementRuleError(
        "invalid", code, message, {"field_errors": [{"field": field, "message": message}]}
    )


def actor_role(principal: Principal) -> str:
    return "none" if principal.active_role is None else principal.active_role.role_code


def correlation_id() -> UUID:
    value = current_correlation_id()
    return UUID(value) if value is not None else uuid4()
