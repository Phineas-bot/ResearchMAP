"""OpenAlex adapter for published-literature search (RM-115, ADR-019).

One request: ``GET https://api.openalex.org/works`` with the query text, asking only for
the allowlisted fields. Nothing else about a proposal is sent (policy §4.3).
"""

import html
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from email.message import Message
from typing import Any, cast
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.integrations.scholarly import (
    LiteratureResult,
    LiteratureWork,
    ScholarlyProviderError,
)

API_URL = "https://api.openalex.org/works"
ADAPTER_VERSION = "openalex-works-v1"
SELECT = (
    "id,doi,display_name,publication_year,primary_location,cited_by_count,open_access,authorships"
)
MAX_QUERY = 500
MAX_TEXT = 500
SHOWN_AUTHORS = 3
_TAGS = re.compile(r"<[^>]+>")


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes


HttpRequest = Callable[[Request, float], HttpResponse]


def _default_request(request: Request, timeout: float) -> HttpResponse:
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed API host
            return HttpResponse(response.status, dict(response.headers.items()), response.read())
    except HTTPError as error:
        headers: Message = error.headers
        return HttpResponse(error.code, dict(headers.items()), error.read())
    except (URLError, TimeoutError, OSError) as error:
        raise ScholarlyProviderError("unavailable") from error


def _text(value: object, limit: int = MAX_TEXT) -> str | None:
    """Plain text: OpenAlex titles can carry markup such as <i>, and entities."""
    if not isinstance(value, str):
        return None
    cleaned = " ".join(html.unescape(_TAGS.sub("", value)).split())
    return cleaned[:limit] or None


def _https(value: object) -> str | None:
    return value if isinstance(value, str) and value.startswith("https://") else None


def _work(item: Mapping[str, Any]) -> LiteratureWork | None:
    provider_work_id = _https(item.get("id"))
    title = _text(item.get("display_name"))
    if provider_work_id is None or title is None:
        return None
    authorships = item.get("authorships")
    names = [
        name
        for authorship in (authorships if isinstance(authorships, list) else [])
        if isinstance(authorship, dict)
        and (
            name := _text(
                cast(dict[str, Any], authorship.get("author") or {}).get("display_name"), 200
            )
        )
    ]
    location = item.get("primary_location")
    source = (
        cast(dict[str, Any], location.get("source") or {}) if isinstance(location, dict) else {}
    )
    open_access = item.get("open_access")
    year = item.get("publication_year")
    cited = item.get("cited_by_count")
    doi = _https(item.get("doi"))
    return LiteratureWork(
        provider_work_id=provider_work_id,
        doi=doi,
        title=title,
        authors=tuple(names[:SHOWN_AUTHORS]),
        author_count=len(names),
        year=year if isinstance(year, int) else None,
        venue=_text(source.get("display_name"), 300),
        cited_by_count=cited if isinstance(cited, int) and cited >= 0 else 0,
        open_access_url=_https(cast(dict[str, Any], open_access).get("oa_url"))
        if isinstance(open_access, dict)
        else None,
        landing_url=doi or provider_work_id,
    )


class OpenAlexProvider:
    provider = "openalex"
    adapter_version = ADAPTER_VERSION

    def __init__(
        self,
        *,
        api_key: str | None,
        mailto: str | None,
        timeout_seconds: float,
        request: HttpRequest = _default_request,
    ) -> None:
        self._api_key = api_key
        self._mailto = mailto
        self._timeout = timeout_seconds
        self._request = request

    def search(self, query: str, *, limit: int) -> LiteratureResult:
        parameters = {"search": query[:MAX_QUERY], "per_page": str(limit), "select": SELECT}
        if self._api_key:
            parameters["api_key"] = self._api_key
        if self._mailto:
            parameters["mailto"] = self._mailto
        request = Request(
            f"{API_URL}?{urlencode(parameters)}",
            headers={"Accept": "application/json", "User-Agent": "ResearchMAP/1"},
        )
        response = self._request(request, self._timeout)
        if response.status == 429:
            raise ScholarlyProviderError("rate_limited")
        if 400 <= response.status < 500:
            raise ScholarlyProviderError("rejected", f"status {response.status}")
        if response.status != 200:
            raise ScholarlyProviderError("unavailable", f"status {response.status}")
        try:
            payload = json.loads(response.body)
        except ValueError as error:
            raise ScholarlyProviderError("unavailable", "invalid JSON") from error
        if not isinstance(payload, dict):
            raise ScholarlyProviderError("unavailable", "unexpected payload")
        results = payload.get("results")
        meta = payload.get("meta")
        works = tuple(
            work
            for item in (results if isinstance(results, list) else [])[:limit]
            if isinstance(item, dict) and (work := _work(cast(dict[str, Any], item)))
        )
        count = meta.get("count") if isinstance(meta, dict) else None
        return LiteratureResult(
            total=count if isinstance(count, int) and count >= len(works) else len(works),
            works=works,
        )
