"""Provider-independent repository metadata contract."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

ProviderFailure = Literal["authentication_failed", "not_found", "rate_limited", "unavailable"]


@dataclass(frozen=True, slots=True)
class RepositoryMetadata:
    """The explicit metadata allowlist accepted from repository providers."""

    provider_repository_id: str
    canonical_url: str
    owner: str
    name: str
    description: str | None
    default_branch: str
    primary_language: str | None
    license_spdx: str | None
    visibility: Literal["public", "private"]
    archived: bool
    provider_updated_at: datetime


class RepositoryProviderError(Exception):
    """A classified failure which intentionally discards provider error text."""

    def __init__(
        self,
        kind: ProviderFailure,
        _unsafe_detail: str | None = None,
        *,
        retry_at: datetime | None = None,
    ) -> None:
        super().__init__(kind)
        self.kind = kind
        self.retry_at = retry_at


class RepositoryProvider(Protocol):
    provider: str
    adapter_version: str

    def fetch(self, owner: str, name: str) -> RepositoryMetadata: ...
