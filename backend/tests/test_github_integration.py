"""The GitHub adapter validates targets and maps only approved metadata."""

import json
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any
from urllib.request import Request

import pytest

from app.integrations.github import GitHubRepositoryProvider, HttpResponse, parse_repository_url
from app.integrations.repositories import RepositoryProviderError


def github_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": 984321,
        "html_url": "https://github.com/researchmap/sensor-firmware",
        "owner": {"login": "researchmap", "private_profile_field": "not-cached"},
        "name": "sensor-firmware",
        "description": "Firmware for campus occupancy sensors.",
        "default_branch": "main",
        "language": "Rust",
        "license": {"spdx_id": "MIT", "url": "not-cached"},
        "private": False,
        "archived": False,
        "updated_at": "2026-09-28T08:30:00Z",
        # Activity fields are deliberately present and must never enter the domain model.
        "stargazers_count": 9001,
        "forks_count": 42,
        "subscribers_count": 17,
        "pushed_at": "2026-09-29T12:00:00Z",
    }
    payload.update(overrides)
    return payload


def response(status: int, payload: Any, **headers: str) -> HttpResponse:
    return HttpResponse(status, headers, json.dumps(payload).encode())


def test_only_canonical_github_repository_urls_are_accepted() -> None:
    assert (
        parse_repository_url(" https://github.com/researchmap/sensor-firmware.git/ ").url
        == "https://github.com/researchmap/sensor-firmware"
    )

    for unsafe in (
        "http://github.com/researchmap/sensor-firmware",
        "https://github.example/researchmap/sensor-firmware",
        "https://github.com/researchmap/sensor-firmware/issues",
        "https://github.com/researchmap/sensor-firmware?token=secret",
        "https://user:secret@github.com/researchmap/sensor-firmware",
        "https://github.com:invalid/researchmap/sensor-firmware",
    ):
        with pytest.raises(ValueError):
            parse_repository_url(unsafe)


def test_adapter_maps_the_allowlist_and_sends_credentials_only_to_the_api() -> None:
    captured: list[tuple[Request, float]] = []

    def request(value: Request, timeout: float) -> HttpResponse:
        captured.append((value, timeout))
        return response(200, github_payload())

    provider = GitHubRepositoryProvider(
        token="ghp_server_secret", timeout_seconds=2.5, request=request
    )
    metadata = provider.fetch("researchmap", "sensor-firmware")

    assert asdict(metadata) == {
        "provider_repository_id": "984321",
        "canonical_url": "https://github.com/researchmap/sensor-firmware",
        "owner": "researchmap",
        "name": "sensor-firmware",
        "description": "Firmware for campus occupancy sensors.",
        "default_branch": "main",
        "primary_language": "Rust",
        "license_spdx": "MIT",
        "visibility": "public",
        "archived": False,
        "provider_updated_at": datetime(2026, 9, 28, 8, 30, tzinfo=UTC),
    }
    sent, timeout = captured[0]
    assert sent.full_url == "https://api.github.com/repos/researchmap/sensor-firmware"
    assert sent.get_header("Authorization") == "Bearer ghp_server_secret"
    assert timeout == 2.5
    assert not ({"stars", "forks", "commits", "activity"} & asdict(metadata).keys())


@pytest.mark.parametrize(
    ("status", "headers", "expected"),
    [
        (401, {}, "authentication_failed"),
        (404, {}, "not_found"),
        (429, {"Retry-After": "60"}, "rate_limited"),
        (403, {"X-RateLimit-Remaining": "0"}, "rate_limited"),
        (500, {}, "unavailable"),
    ],
)
def test_provider_failures_are_classified_without_exposing_response_text(
    status: int, headers: dict[str, str], expected: str
) -> None:
    unsafe = "provider says token ghp_do-not-leak is invalid"
    provider = GitHubRepositoryProvider(
        token=None,
        timeout_seconds=2,
        request=lambda _request, _timeout: response(status, {"message": unsafe}, **headers),
    )

    with pytest.raises(RepositoryProviderError) as caught:
        provider.fetch("researchmap", "sensor-firmware")

    assert caught.value.kind == expected
    assert unsafe not in str(caught.value)
    assert "ghp_" not in repr(caught.value)
