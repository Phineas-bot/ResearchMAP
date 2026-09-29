"""Minimal server-side GitHub REST repository adapter."""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.message import Message
from typing import Any, cast
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from app.integrations.repositories import RepositoryMetadata, RepositoryProviderError

GITHUB_HOSTS = frozenset({"github.com", "www.github.com"})
ADAPTER_VERSION = "github-rest-v1"


@dataclass(frozen=True, slots=True)
class RepositoryReference:
    owner: str
    name: str
    url: str


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes


HttpRequest = Callable[[Request, float], HttpResponse]


def parse_repository_url(value: str) -> RepositoryReference:
    """Accept one canonical GitHub owner/repository URL and reject arbitrary hosts."""
    parsed = urlsplit(value.strip())
    if (
        parsed.scheme != "https"
        or parsed.hostname not in GITHUB_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Enter a full https://github.com/owner/repository URL.")
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) != 2:
        raise ValueError("Enter a GitHub repository URL with an owner and repository name.")
    owner, name = parts
    if name.endswith(".git"):
        name = name[:-4]
    if not owner or not name or len(owner) > 100 or len(name) > 100:
        raise ValueError("Enter a valid GitHub owner and repository name.")
    if any(
        character not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-."
        for character in owner
    ):
        raise ValueError("Enter a valid GitHub owner.")
    if any(
        character not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._"
        for character in name
    ):
        raise ValueError("Enter a valid GitHub repository name.")
    return RepositoryReference(owner, name, f"https://github.com/{owner}/{name}")


def _default_request(request: Request, timeout: float) -> HttpResponse:
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed API host
            return HttpResponse(response.status, dict(response.headers.items()), response.read())
    except HTTPError as error:
        headers: Message = error.headers
        return HttpResponse(error.code, dict(headers.items()), error.read())
    except (URLError, TimeoutError, OSError) as error:
        raise RepositoryProviderError("unavailable") from error


def _timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError
    return parsed.astimezone(UTC)


def _rate_limit_retry(headers: Mapping[str, str]) -> datetime | None:
    lowered = {key.lower(): value for key, value in headers.items()}
    retry_after = lowered.get("retry-after")
    if retry_after is not None:
        try:
            return datetime.now(UTC) + timedelta(seconds=max(0, int(retry_after)))
        except ValueError:
            return None
    reset = lowered.get("x-ratelimit-reset")
    if reset is not None:
        try:
            return datetime.fromtimestamp(int(reset), UTC)
        except (ValueError, OSError):
            return None
    return None


class GitHubRepositoryProvider:
    provider = "github"
    adapter_version = ADAPTER_VERSION

    def __init__(
        self,
        *,
        token: str | None,
        timeout_seconds: float,
        request: HttpRequest = _default_request,
    ) -> None:
        self._token = token
        self._timeout = timeout_seconds
        self._request = request

    def fetch(self, owner: str, name: str) -> RepositoryMetadata:
        url = f"https://api.github.com/repos/{quote(owner, safe='')}/{quote(name, safe='')}"
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "ResearchMAP/1",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        response = self._request(Request(url, headers=headers), self._timeout)
        remaining = next(
            (
                value
                for key, value in response.headers.items()
                if key.lower() == "x-ratelimit-remaining"
            ),
            None,
        )
        if response.status in {403, 429} and (response.status == 429 or remaining == "0"):
            raise RepositoryProviderError(
                "rate_limited", retry_at=_rate_limit_retry(response.headers)
            )
        if response.status == 401:
            raise RepositoryProviderError("authentication_failed")
        if response.status == 404:
            raise RepositoryProviderError("not_found")
        if response.status != 200:
            raise RepositoryProviderError("unavailable")
        try:
            payload = cast(dict[str, Any], json.loads(response.body))
            repository_owner = payload["owner"]["login"]
            repository_name = payload["name"]
            canonical_url = payload["html_url"]
            default_branch = payload["default_branch"]
            repository_id = str(payload["id"])
            visibility = "private" if payload["private"] else "public"
            license_value = payload.get("license")
            license_spdx = None if license_value is None else license_value.get("spdx_id")
            if license_spdx == "NOASSERTION":
                license_spdx = None
            if not all(
                isinstance(item, str)
                for item in (
                    repository_owner,
                    repository_name,
                    canonical_url,
                    default_branch,
                    repository_id,
                )
            ):
                raise ValueError
            parsed = parse_repository_url(canonical_url)
            if parsed.owner != repository_owner or parsed.name != repository_name:
                raise ValueError
            description = payload.get("description")
            language = payload.get("language")
            archived = payload["archived"]
            if description is not None and not isinstance(description, str):
                raise ValueError
            if language is not None and not isinstance(language, str):
                raise ValueError
            if license_spdx is not None and not isinstance(license_spdx, str):
                raise ValueError
            if not isinstance(archived, bool):
                raise ValueError
            return RepositoryMetadata(
                provider_repository_id=repository_id,
                canonical_url=parsed.url,
                owner=repository_owner,
                name=repository_name,
                description=description,
                default_branch=default_branch,
                primary_language=language,
                license_spdx=license_spdx,
                visibility=visibility,
                archived=archived,
                provider_updated_at=_timestamp(payload["updated_at"]),
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            raise RepositoryProviderError("unavailable") from error
