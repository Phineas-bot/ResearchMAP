"""Provider-independent contract for published-literature search (RM-115, ADR-019).

Domain code asks a ``ScholarlyLiteratureProvider`` for works and receives only the
explicit allowlist below. Provider-specific payloads and error text never cross this line,
so a Crossref adapter can replace or join OpenAlex without changing the domain.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

ScholarlyFailure = Literal["unavailable", "rate_limited", "rejected"]
ScholarlyProviderName = Literal["disabled", "openalex"]
SEARCH_LIMIT = 10
# The longest search text sent to a provider. Callers build the query to fit, so what is
# stored and audited is exactly what leaves (policy §4.3); adapters never shorten it.
MAX_QUERY_LENGTH = 500


@dataclass(frozen=True, slots=True)
class LiteratureWork:
    """One external work, metadata only (owner decision: no abstracts)."""

    provider_work_id: str
    doi: str | None
    title: str
    # The first three authors; ``author_count`` says how many there are in all.
    authors: tuple[str, ...]
    author_count: int
    year: int | None
    venue: str | None
    cited_by_count: int
    open_access_url: str | None
    # Where the title links: the DOI, else the provider's own page for the work.
    landing_url: str


@dataclass(frozen=True, slots=True)
class LiteratureResult:
    total: int
    works: tuple[LiteratureWork, ...]


class ScholarlyProviderError(Exception):
    """A classified failure which intentionally discards the provider's error text."""

    def __init__(self, kind: ScholarlyFailure, _unsafe_detail: str | None = None) -> None:
        super().__init__(kind)
        self.kind = kind


class ScholarlyLiteratureProvider(Protocol):
    provider: str
    adapter_version: str

    def search(self, query: str, *, limit: int) -> LiteratureResult: ...


@dataclass(frozen=True, slots=True)
class ScholarlySettings:
    """``SCHOLARLY_PROVIDER`` turns the search on; it is off by default (policy §4.3)."""

    provider: ScholarlyProviderName = "disabled"
    openalex_api_key: str | None = None
    openalex_mailto: str | None = None
    timeout_seconds: float = 10.0

    @property
    def enabled(self) -> bool:
        return self.provider != "disabled"

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "ScholarlySettings":
        values = os.environ if environ is None else environ
        provider = values.get("SCHOLARLY_PROVIDER", "").strip().lower() or "disabled"
        if provider not in ("disabled", "openalex"):
            raise ValueError("SCHOLARLY_PROVIDER must be disabled or openalex")
        return cls(
            provider=provider,  # type: ignore[arg-type]
            openalex_api_key=values.get("OPENALEX_API_KEY", "").strip() or None,
            openalex_mailto=values.get("OPENALEX_MAILTO", "").strip() or None,
        )


def build_scholarly_provider(settings: ScholarlySettings) -> ScholarlyLiteratureProvider | None:
    """The configured provider, or None when the search is turned off."""
    if settings.provider == "openalex":
        from app.integrations.openalex import OpenAlexProvider

        return OpenAlexProvider(
            api_key=settings.openalex_api_key,
            mailto=settings.openalex_mailto,
            timeout_seconds=settings.timeout_seconds,
        )
    return None
