"""The OpenAlex adapter against a recorded reply; it never reaches the network (RM-115)."""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

import pytest

from app.integrations.openalex import ADAPTER_VERSION, HttpResponse, OpenAlexProvider
from app.integrations.scholarly import (
    MAX_QUERY_LENGTH,
    ScholarlyProviderError,
    ScholarlySettings,
    build_scholarly_provider,
)

RECORDED = (Path(__file__).parent / "fixtures" / "openalex_works.json").read_bytes()


def provider(status: int = 200, body: bytes = RECORDED, seen: list[Request] | None = None):
    def request(sent: Request, timeout: float) -> HttpResponse:
        assert timeout == 10
        if seen is not None:
            seen.append(sent)
        return HttpResponse(status, {}, body)

    return OpenAlexProvider(
        api_key="key-123", mailto="admin@ictuniversity.edu.cm", timeout_seconds=10, request=request
    )


def test_it_sends_only_the_query_and_asks_for_the_allowlisted_fields() -> None:
    seen: list[Request] = []
    provider(seen=seen).search("Fraud Detection for Mobile Money anomaly", limit=10)

    [sent] = seen
    url = urlsplit(sent.full_url)
    assert (url.scheme, url.netloc, url.path) == ("https", "api.openalex.org", "/works")
    assert parse_qs(url.query) == {
        "search": ["Fraud Detection for Mobile Money anomaly"],
        "per_page": ["10"],
        "select": [
            "id,doi,display_name,publication_year,primary_location,cited_by_count,"
            "open_access,authorships"
        ],
        "api_key": ["key-123"],
        "mailto": ["admin@ictuniversity.edu.cm"],
    }
    assert sent.get_method() == "GET"
    assert sent.data is None


def test_it_maps_the_recorded_reply_to_metadata_only() -> None:
    result = provider().search("mobile money fraud", limit=10)

    assert result.total == 6734
    assert len(result.works) == 10
    first, second = result.works[:2]
    assert (
        first.title
        == "Mobile money fraud detection using data analysis and visualization techniques"
    )
    assert first.doi == "https://doi.org/10.1007/s11042-023-16068-4"
    assert first.landing_url == first.doi
    assert first.year == 2023
    assert first.venue == "Multimedia Tools and Applications"
    assert first.cited_by_count == 63
    assert len(first.authors) == 3 and first.author_count == 5
    assert first.open_access_url is None
    assert first.provider_work_id.startswith("https://openalex.org/W")
    assert second.open_access_url is not None and second.open_access_url.startswith("https://")
    assert not hasattr(first, "abstract")


def test_it_cleans_titles_and_drops_unusable_items() -> None:
    reply = {
        "meta": {"count": 3},
        "results": [
            {
                "id": "https://openalex.org/W1",
                "display_name": "<i>Mobile</i> money &amp; fraud",
                "doi": "http://doi.org/x",
                "cited_by_count": -4,
                "authorships": "nonsense",
            },
            {"id": "https://openalex.org/W2"},
            {"display_name": "No identifier"},
        ],
    }
    result = provider(body=json.dumps(reply).encode()).search("q", limit=10)

    [work] = result.works
    assert work.title == "Mobile money & fraud"
    # Only https links are kept; the work then links to its OpenAlex page.
    assert work.doi is None and work.landing_url == "https://openalex.org/W1"
    assert work.cited_by_count == 0 and work.authors == () and work.author_count == 0
    assert work.year is None and work.venue is None


def test_nested_values_of_the_wrong_shape_are_ignored_not_fatal() -> None:
    reply = {
        "meta": {"count": 1},
        "results": [
            {
                "id": "https://openalex.org/W1",
                "display_name": "Mobile money",
                "authorships": [{"author": "Ada"}, "Grace", {"author": {"display_name": "Alan"}}],
                "primary_location": {"source": "a journal"},
                "open_access": "yes",
            }
        ],
    }
    [work] = provider(body=json.dumps(reply).encode()).search("q", limit=10).works

    assert work.authors == ("Alan",) and work.author_count == 1
    assert work.venue is None and work.open_access_url is None


def test_a_query_longer_than_the_limit_is_refused_not_shortened() -> None:
    seen: list[Request] = []
    with pytest.raises(ScholarlyProviderError) as raised:
        provider(seen=seen).search("x" * (MAX_QUERY_LENGTH + 1), limit=10)
    assert raised.value.kind == "rejected"
    assert seen == []


@pytest.mark.parametrize(
    ("status", "body", "kind"),
    [
        (429, b"{}", "rate_limited"),
        (403, b"{}", "rejected"),
        (400, b"{}", "rejected"),
        (503, b"{}", "unavailable"),
        (200, b"not json", "unavailable"),
        (200, b"[]", "unavailable"),
    ],
)
def test_failures_are_classified_without_the_provider_text(
    status: int, body: bytes, kind: str
) -> None:
    with pytest.raises(ScholarlyProviderError) as raised:
        provider(status, body).search("q", limit=10)
    assert raised.value.kind == kind
    assert str(raised.value) == kind


def test_it_is_off_unless_a_deployment_turns_it_on() -> None:
    assert ScholarlySettings.from_environment({}).enabled is False
    assert build_scholarly_provider(ScholarlySettings.from_environment({})) is None
    on = ScholarlySettings.from_environment(
        {"SCHOLARLY_PROVIDER": "OpenAlex", "OPENALEX_MAILTO": " admin@ictuniversity.edu.cm "}
    )
    assert on.enabled and on.openalex_mailto == "admin@ictuniversity.edu.cm"
    built = build_scholarly_provider(on)
    assert built is not None and built.adapter_version == ADAPTER_VERSION
    with pytest.raises(ValueError):
        ScholarlySettings.from_environment({"SCHOLARLY_PROVIDER": "crossref"})
