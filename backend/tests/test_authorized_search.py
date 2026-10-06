# pyright: reportMissingParameterType=false, reportUnknownArgumentType=false, reportUnknownParameterType=false

from collections.abc import Mapping
from typing import Any
from uuid import UUID

import pytest
from api_support import API, body
from conftest import TEST_EMBEDDER
from research_support import Actor, approved_work, department_of, grant, moved
from sqlalchemy import Engine, text
from submission_support import open_submission, pdf_bytes, scan, submit, uploaded

from app.documents_submissions.jobs import submission_outbox_handlers
from app.documents_submissions.processing_jobs import (
    processing_job_handlers,
    processing_outbox_handlers,
)
from app.documents_submissions.storage import SubmissionFileStore
from app.integrations.documents import ExtractedDocument, ExtractedPage
from app.intelligence.embeddings import Embedder, EmbedderProvider, ModelUnavailableError
from app.research_knowledge.search_jobs import search_job_handlers, search_outbox_handlers
from app.system.work import relay_outbox, run_next_job

pytestmark = pytest.mark.postgres


class StubDocumentParser:
    name = "stub-parser"
    version = "1.0"
    configuration: Mapping[str, object] = {"normalization": "researchmap-text-v1"}

    def __init__(self, value: str) -> None:
        self.value = value

    def extract(self, storage_id: str, media_type: str, request_id: str) -> ExtractedDocument:
        return ExtractedDocument(
            kind="pdf", pages=(ExtractedPage(1, self.value),), text=None, warnings=()
        )


def test_system_administrator_has_no_research_search_authority(app_factory, people) -> None:
    assert people
    administrator = Actor(app_factory(), "admin")

    response = administrator.client.get(f"{API}/research-search?q=research")

    assert response.status_code == 403
    assert body(response)["error"]["code"] == "forbidden"


def submitted_version(
    app_factory,
    database: Engine,
    store: SubmissionFileStore,
    *,
    owner_name: str,
    department: str,
    text_value: str,
) -> tuple[Actor, dict[str, Any]]:
    work_id = approved_work(app_factory, owner=owner_name, department=department)
    assert relay_outbox(database, submission_outbox_handlers(), batch_size=200) >= 1
    owner = Actor(app_factory(), owner_name)
    moved(owner, work_id, "START_DRAFT_SUBMISSION", 0)
    submission_id = open_submission(owner, work_id)
    version = uploaded(owner, submission_id, pdf_bytes(text_value))
    assert scan(database, store) == ["succeeded"]
    assert relay_outbox(database, processing_outbox_handlers(), batch_size=200) >= 1
    assert (
        run_next_job(
            database,
            processing_job_handlers(store, StubDocumentParser(text_value)),
            worker_id="rm050-processing",
            lease_seconds=60,
        )
        == "succeeded"
    )
    response = submit(owner, submission_id, version["id"], "SUBMIT_DRAFT", 1)
    assert response.status_code == 201, response.text
    return owner, version


def project_search(database: Engine) -> None:
    relay_outbox(database, search_outbox_handlers(), batch_size=500)
    handlers = search_job_handlers(EmbedderProvider(lambda: TEST_EMBEDDER))
    while run_next_job(database, handlers, worker_id="rm050-search", lease_seconds=60) is not None:
        pass


def observable(page: dict[str, Any]) -> dict[str, Any]:
    return {
        "mode": page["mode"],
        "index_state": page["index_state"],
        "total": page["total"],
        "research_type_facets": page["research_type_facets"],
        "department_facets": page["department_facets"],
        "items": page["items"],
        "next_cursor": page["next_cursor"],
    }


def test_hidden_stronger_match_cannot_influence_any_search_observable(
    app_factory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    owner, first = submitted_version(
        app_factory,
        database,
        submission_store,
        owner_name="researcher",
        department="CS",
        text_value="Campus energy management using meter observations",
    )
    project_search(database)
    _owner, second = submitted_version(
        app_factory,
        database,
        submission_store,
        owner_name="researcher",
        department="CS",
        text_value="Thermal occupancy sensors for university buildings",
    )
    project_search(database)

    path = f"{API}/research-search?q=quantum+topology&limit=1"
    before = body(owner.client.get(path))
    assert before["total"] == 2
    assert before["mode"] == "HYBRID"
    assert before["index_state"] == "READY"
    assert before["visibility"] == "AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY"
    assert {item["submission_version_id"] for item in before["items"]}.issubset(
        {first["id"], second["id"]}
    )
    assert before["next_cursor"] is not None

    mathematician = Actor(app_factory(), "mathematician")
    grant(
        app_factory,
        people["coordinator"],
        "department_coordinator",
        department_id=department_of(mathematician),
    )
    _hidden_owner, hidden = submitted_version(
        app_factory,
        database,
        submission_store,
        owner_name="mathematician",
        department="MATH",
        text_value="Quantum topology quantum topology exact semantic target",
    )
    project_search(database)
    after = body(owner.client.get(path))

    assert observable(after) == observable(before)
    assert hidden["id"] not in str(after)
    second_page = owner.client.get(path + f"&cursor={before['next_cursor']}")
    assert second_page.status_code == 200, second_page.text
    assert body(second_page)["total"] == 2
    assert hidden["id"] not in second_page.text


def test_visible_stale_state_degrades_without_exposing_failure_details(
    app_factory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    owner, version = submitted_version(
        app_factory,
        database,
        submission_store,
        owner_name="researcher",
        department="CS",
        text_value="Solar microgrid planning and campus demand",
    )
    project_search(database)
    with database.begin() as connection:
        connection.execute(
            text(
                "UPDATE research_search_states SET status = 'FAILED', "
                "failure_code = 'index_unavailable', completed_at = now() "
                "WHERE submission_version_id = :version"
            ),
            {"version": version["id"]},
        )
    response = owner.client.get(f"{API}/research-search?q=solar+campus")
    assert response.status_code == 200, response.text
    page = body(response)
    assert page["mode"] == "KEYWORD_ONLY"
    assert page["index_state"] == "STALE"
    assert page["degraded_reason"] == "visible_index_incomplete"
    assert page["total"] == 1
    assert "index_unavailable" not in response.text


def _missing_model() -> Embedder:
    raise ModelUnavailableError("The model files are missing.")


def test_a_ready_index_without_the_model_names_the_model_as_the_reason(
    app_factory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    """RM-096: the index is judged against the pinned model, not the loaded one."""
    owner, _version = submitted_version(
        app_factory,
        database,
        submission_store,
        owner_name="researcher",
        department="CS",
        text_value="Solar microgrid planning and campus demand",
    )
    project_search(database)
    ready = body(owner.client.get(f"{API}/research-search?q=solar+campus"))
    assert (ready["mode"], ready["index_state"], ready["degraded_reason"]) == (
        "HYBRID",
        "READY",
        None,
    )

    without_model = Actor(
        app_factory(search_embedders=EmbedderProvider(_missing_model, spec=TEST_EMBEDDER.spec)),
        "researcher",
    )
    page = body(without_model.client.get(f"{API}/research-search?q=solar+campus"))
    assert (page["mode"], page["index_state"], page["degraded_reason"]) == (
        "KEYWORD_ONLY",
        "READY",
        "model_unavailable",
    )
    assert page["model"] is None
    assert page["total"] == 1
    assert "missing" not in str(page)


def test_the_api_loads_the_search_model_before_serving(app_factory) -> None:
    loads: list[str] = []

    def load() -> Embedder:
        loads.append("loaded")
        return TEST_EMBEDDER

    with app_factory(search_embedders=EmbedderProvider(load)) as client:
        assert loads == ["loaded"]
        client.get(f"{API}/system/health")
    assert loads == ["loaded"]
    # A model that can't load leaves the API serving, with search keyword-only.
    with app_factory(search_embedders=EmbedderProvider(_missing_model)) as client:
        assert client.get(f"{API}/system/health").status_code == 200
