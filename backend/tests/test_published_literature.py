"""Published literature for a proposal, owner only, from title and keywords (RM-115)."""

from typing import Any
from uuid import UUID

import pytest
from api_support import API, body, csrf, current_semester
from conftest import AppFactory
from research_support import Actor
from sqlalchemy import Engine, select

from app.governance_audit.public import audit_trail
from app.integrations.scholarly import (
    MAX_QUERY_LENGTH,
    LiteratureResult,
    LiteratureWork,
    ScholarlyFailure,
    ScholarlyProviderError,
)
from app.research_knowledge.jobs import literature_job_handlers
from app.system.work import background_jobs, run_next_job

pytestmark = pytest.mark.postgres

PROPOSAL: dict[str, Any] = {
    "research_type": "BSC_PROJECT",
    "title": "Fraud Detection for Mobile Money",
    "abstract": "A confidential argument that must never leave ResearchMAP.",
    "keywords": ["Fraud Detection", "Mobile Money", "Anomaly"],
    "methodology_summary": "Also never sent.",
}


class FakeOpenAlex:
    provider = "openalex"
    adapter_version = "openalex-works-v1"

    def __init__(self, failure: ScholarlyFailure | None = None) -> None:
        self.queries: list[str] = []
        self.failure: ScholarlyFailure | None = failure

    def search(self, query: str, *, limit: int) -> LiteratureResult:
        self.queries.append(query)
        assert limit == 10
        if self.failure:
            raise ScholarlyProviderError(self.failure, "provider said something private")
        work = LiteratureWork(
            provider_work_id="https://openalex.org/W1",
            doi="https://doi.org/10.1007/s11042-023-16068-4",
            title="Mobile money fraud detection using data analysis and visualization techniques",
            authors=("Rizik M. H. Al-Sayyed", "Esraa Alhenawi", "Hadeel Alazzam"),
            author_count=5,
            year=2023,
            venue="Multimedia Tools and Applications",
            cited_by_count=63,
            open_access_url=None,
            landing_url="https://doi.org/10.1007/s11042-023-16068-4",
        )
        return LiteratureResult(total=6734, works=(work,))


def draft(actor: Actor, **fields: Any) -> dict[str, Any]:
    response = actor.client.post(
        f"{API}/proposals",
        json={"semester_id": current_semester(actor.client)} | PROPOSAL | fields,
        headers=csrf(actor.me),
    )
    assert response.status_code == 201, response.text
    return body(response)


def search(actor: Actor, proposal: dict[str, Any]) -> Any:
    return actor.client.post(
        f"{API}/proposal-versions/{proposal['current_revision']['id']}/literature-searches",
        headers=csrf(actor.me),
    )


def read(actor: Actor, proposal: dict[str, Any]) -> Any:
    return actor.client.get(f"{API}/proposals/{proposal['id']}/literature")


def work(database: Engine, provider: FakeOpenAlex | None) -> None:
    handlers = literature_job_handlers(provider)
    while run_next_job(database, handlers, worker_id="test-worker", lease_seconds=60):
        pass


def test_the_owner_finds_published_literature_from_title_and_keywords_only(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    openalex = FakeOpenAlex()
    researcher = Actor(app_factory(scholarly_provider=openalex), "researcher")
    proposal = draft(researcher)

    before = body(read(researcher, proposal))
    assert before == {"enabled": True, "reference_version_number": 1, "search": None}

    queued = search(researcher, proposal)
    assert queued.status_code == 202, queued.text
    assert body(queued)["search"]["status"] == "queued"
    work(database, openalex)

    sent = "Fraud Detection for Mobile Money Fraud Detection Mobile Money Anomaly"
    # Policy 4.3: the title and keywords, nothing else.
    assert openalex.queries == [sent]
    found = body(read(researcher, proposal))["search"]
    assert found["status"] == "completed"
    assert found["version_number"] == 1
    assert found["provider"] == {
        "id": "openalex",
        "name": "OpenAlex",
        "adapter_version": "openalex-works-v1",
    }
    assert found["query"] == {
        "title": "Fraud Detection for Mobile Money",
        "keywords": ["Fraud Detection", "Mobile Money", "Anomaly"],
        "text": sent,
    }
    assert found["total_results"] == 6734
    assert found["failure_reference"] is None
    [result] = found["works"]
    assert result == {
        "rank": 1,
        "title": "Mobile money fraud detection using data analysis and visualization techniques",
        "authors": ["Rizik M. H. Al-Sayyed", "Esraa Alhenawi", "Hadeel Alazzam"],
        "author_count": 5,
        "year": 2023,
        "venue": "Multimedia Tools and Applications",
        "cited_by_count": 63,
        "doi": "https://doi.org/10.1007/s11042-023-16068-4",
        "url": "https://doi.org/10.1007/s11042-023-16068-4",
        "open_access_url": None,
    }

    with database.connect() as connection:
        [record] = [
            item
            for item in audit_trail(connection, resource_id=UUID(proposal["id"]))
            if item.action == "literature.search_requested"
        ]
    assert record.details["query"] == sent
    assert record.details["provider"] == "openalex"
    assert "confidential" not in str(record.details)


def test_the_same_search_within_a_week_reuses_the_stored_result(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    openalex = FakeOpenAlex()
    researcher = Actor(app_factory(scholarly_provider=openalex), "researcher")
    proposal = draft(researcher)
    first = body(search(researcher, proposal))["search"]["id"]
    again = search(researcher, proposal)
    assert again.status_code == 200
    assert body(again)["search"]["id"] == first
    work(database, openalex)
    reused = search(researcher, proposal)
    assert reused.status_code == 200
    assert body(reused)["search"]["status"] == "completed"
    assert len(openalex.queries) == 1

    # A newer revision makes the result out of date; searching it asks again.
    saved = researcher.client.post(
        f"{API}/proposals/{proposal['id']}/versions",
        json={
            "base_version_number": 1,
            "title": PROPOSAL["title"],
            "abstract": PROPOSAL["abstract"],
            "keywords": ["Mobile Money", "Machine Learning"],
            "methodology_summary": PROPOSAL["methodology_summary"],
        },
        headers=csrf(researcher.me),
    )
    assert saved.status_code == 201, saved.text
    stale = body(read(researcher, proposal))
    assert stale["reference_version_number"] == 2
    assert stale["search"]["version_number"] == 1
    fresh = search(researcher, body(saved))
    assert fresh.status_code == 202
    work(database, openalex)
    assert openalex.queries[-1] == "Fraud Detection for Mobile Money Mobile Money Machine Learning"


def test_a_long_title_and_keywords_store_exactly_what_was_sent(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    openalex = FakeOpenAlex()
    researcher = Actor(app_factory(scholarly_provider=openalex), "researcher")
    title = ("Mobile money fraud " * 20)[:300].strip()
    keywords = [f"keyword {index} ".ljust(50, "k") for index in range(10)]
    proposal = draft(researcher, title=title, keywords=keywords)
    search(researcher, proposal)
    work(database, openalex)

    found = body(read(researcher, proposal))["search"]
    sent = found["query"]["text"]
    # Whole keywords only, as many as fit; what is stored is what was sent.
    assert len(sent) <= MAX_QUERY_LENGTH
    assert openalex.queries == [sent]
    assert found["query"]["title"] == title
    assert found["query"]["keywords"] == keywords[:3]
    assert sent == " ".join([title, *keywords[:3]])
    with database.connect() as connection:
        [record] = [
            item
            for item in audit_trail(connection, resource_id=UUID(proposal["id"]))
            if item.action == "literature.search_requested"
        ]
    assert record.details["query"] == sent


class BrokenAdapter(FakeOpenAlex):
    def search(self, query: str, *, limit: int) -> LiteratureResult:
        self.queries.append(query)
        raise AttributeError("'str' object has no attribute 'get'")


def test_an_adapter_defect_is_recorded_as_a_failure_not_left_searching(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    broken = BrokenAdapter()
    researcher = Actor(app_factory(scholarly_provider=broken), "researcher")
    proposal = draft(researcher)
    search(researcher, proposal)
    work(database, broken)

    failed = body(read(researcher, proposal))["search"]
    assert failed["status"] == "failed"
    assert failed["failure_kind"] == "unavailable"
    assert len(broken.queries) == 1
    with database.connect() as connection:
        statuses = set(connection.execute(select(background_jobs.c.status)).scalars())
    assert statuses == {"succeeded"}


def test_only_the_owner_can_search_or_read(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    openalex = FakeOpenAlex()
    researcher = Actor(app_factory(scholarly_provider=openalex), "researcher")
    proposal = draft(researcher)
    search(researcher, proposal)
    submitted = researcher.client.post(
        f"{API}/proposals/{proposal['id']}/submit",
        json={"base_version_number": 1},
        headers=csrf(researcher.me),
    )
    assert submitted.status_code == 200, submitted.text

    # The department coordinator can open the submitted proposal, but not its searches.
    coordinator = Actor(app_factory(scholarly_provider=openalex), "coordinator")
    assert read(coordinator, proposal).status_code in {403, 404}
    assert search(coordinator, proposal).status_code in {403, 404}
    stranger = Actor(app_factory(scholarly_provider=openalex), "mathematician")
    assert read(stranger, proposal).status_code == 404
    assert search(stranger, proposal).status_code == 404
    assert body(search(stranger, proposal))["error"]["code"] == "not_found"


def test_a_provider_failure_is_recorded_and_changes_nothing_else(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    openalex = FakeOpenAlex(failure="rate_limited")
    researcher = Actor(app_factory(scholarly_provider=openalex), "researcher")
    proposal = draft(researcher)
    search(researcher, proposal)
    work(database, openalex)

    failed = body(read(researcher, proposal))["search"]
    assert failed["status"] == "failed"
    assert failed["failure_kind"] == "rate_limited"
    assert len(failed["failure_reference"]) == 8
    assert failed["works"] == []
    assert "private" not in str(failed)
    with database.connect() as connection:
        statuses = set(connection.execute(select(background_jobs.c.status)).scalars())
    # The job finished; the failure lives on the search, not as a retrying job.
    assert statuses == {"succeeded"}
    # A failed search is not reused: trying again asks again.
    assert search(researcher, proposal).status_code == 202
    assert body(read(researcher, proposal))["search"]["status"] == "queued"


def test_it_says_when_searching_is_turned_off(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    researcher = Actor(app_factory(), "researcher")
    proposal = draft(researcher)

    assert body(read(researcher, proposal))["enabled"] is False
    refused = search(researcher, proposal)
    assert refused.status_code == 409
    assert body(refused)["error"]["code"] == "literature_search_disabled"
