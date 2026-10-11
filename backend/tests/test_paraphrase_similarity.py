"""Paraphrase similarity v2 end to end (RM-106, ADR-018), with test models.

The hashing embedder and reranker stand in for BGE-M3 and its reranker, so these tests
check the pipeline, visibility, explanations and job handling, not model quality: that
is measured by the evaluation suite on ``similarity-paraphrase-v1``.
"""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, body
from conftest import TEST_EMBEDDER, AppFactory
from research_support import Actor, approved_work, department_of, moved, person
from sqlalchemy import Connection, Engine, text
from submission_support import open_submission, pdf_bytes, scan, submit, uploaded

from app.documents_submissions.jobs import submission_outbox_handlers
from app.documents_submissions.processing_jobs import (
    processing_job_handlers,
    processing_outbox_handlers,
)
from app.documents_submissions.storage import SubmissionFileStore
from app.integrations.documents import ExtractedDocument, ExtractedPage
from app.integrations.public import (
    AIGateway,
    GatewayConfiguration,
    ProviderCall,
    ProviderReply,
)
from app.intelligence.embeddings import (
    EmbedderProvider,
    EntailmentProvider,
    HashingEntailment,
    HashingReranker,
    RerankerProvider,
)
from app.quality_integrity import similarity_v2
from app.quality_integrity.similarity import SIMILARITY_JOB
from app.quality_integrity.similarity_jobs import (
    similarity_job_handlers,
    similarity_outbox_handlers,
)
from app.system.work import (
    ClaimedJob,
    JobHandler,
    enqueue_job,
    relay_outbox,
    run_next_job,
    utc_now,
)

pytestmark = pytest.mark.postgres

HEATING = (
    "Occupancy sensors were used to schedule heating in lecture halls, which reduced "
    "the campus energy demand by eighteen percent over one semester."
)
MALARIA = (
    "Weekly malaria cases were forecast four weeks ahead from rainfall and temperature "
    "data, with a mean absolute error of eleven cases per health district."
)


class StubParser:
    name = "stub-parser"
    version = "1.0"
    configuration: Mapping[str, object] = {"normalization": "researchmap-text-v1"}

    def __init__(self, text_value: str) -> None:
        self.result = ExtractedDocument(
            kind="pdf", pages=(ExtractedPage(1, text_value),), text=None, warnings=()
        )

    def extract(self, storage_id: str, media_type: str, request_id: str) -> ExtractedDocument:
        return self.result


@dataclass
class ExplainingProvider:
    name: str = "fake-local"
    locality: str = "local"
    adapter_version: str = "fake-v1"
    model: str = "fake-model"
    model_revision: str = "rev-1"
    calls: list[ProviderCall] = field(default_factory=list[ProviderCall])
    # Which inputs the reply cites: both passages by default.
    cite: tuple[int, ...] = (0, 1)

    def complete(self, call: ProviderCall, timeout_seconds: float) -> ProviderReply:
        self.calls.append(call)
        cited = [call.inputs[index].reference for index in self.cite]
        content = json.dumps(
            {
                "explanation": "Both passages report the same result in the same words.",
                "source_references": cited,
            }
        )
        return ProviderReply(content=content, model=self.model, model_revision=self.model_revision)


def _submitted(
    app_factory: AppFactory,
    database: Engine,
    store: SubmissionFileStore,
    text_value: str,
    *,
    owner: str = "researcher",
) -> dict[str, Any]:
    work_id = approved_work(app_factory, owner=owner)
    relay_outbox(database, submission_outbox_handlers(), batch_size=200)
    actor = Actor(app_factory(), owner)
    moved(actor, work_id, "START_DRAFT_SUBMISSION", 0)
    submission_id = open_submission(actor, work_id)
    version = uploaded(actor, submission_id, pdf_bytes(text_value))
    assert scan(database, store) == ["succeeded"]
    relay_outbox(database, processing_outbox_handlers(), batch_size=200)
    assert (
        run_next_job(
            database,
            processing_job_handlers(store, StubParser(text_value)),
            worker_id="rm106-processing",
            lease_seconds=60,
        )
        == "succeeded"
    )
    response = submit(actor, submission_id, version["id"], "SUBMIT_DRAFT", 1)
    assert response.status_code == 201, response.text
    return version


def _run(database: Engine, gateway: AIGateway | None = None) -> list[str]:
    relay_outbox(database, similarity_outbox_handlers(), batch_size=200)
    handlers = similarity_job_handlers(
        EmbedderProvider(lambda: TEST_EMBEDDER),
        RerankerProvider(HashingReranker),
        gateway,
        EntailmentProvider(HashingEntailment),
    )
    outcomes: list[str] = []
    for minutes in range(4):
        clock: Callable[[], Any] = lambda minutes=minutes: utc_now() + timedelta(minutes=minutes)  # noqa: E731
        while (
            outcome := run_next_job(
                database, handlers, worker_id="rm106", lease_seconds=60, now=clock
            )
        ) is not None:
            outcomes.append(outcome)
    return outcomes


def _report(actor: Actor, version_id: str) -> dict[str, Any]:
    response = actor.client.get(f"{API}/submission-versions/{version_id}/similarity-reports")
    assert response.status_code == 200, response.text
    return body(response)["items"][0]


def test_labelled_groups_coverage_and_explanations_follow_what_the_viewer_may_see(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    cs = department_of(Actor(app_factory(), "researcher"))
    person(app_factory, "olga", "Olga Other", [{"role_code": "researcher", "department_id": cs}])
    visible = _submitted(
        app_factory, database, submission_store, f"Chapter 1 Introduction\n{HEATING}\n"
    )
    hidden = _submitted(
        app_factory,
        database,
        submission_store,
        f"Chapter 1 Introduction\n{MALARIA}\n",
        owner="olga",
    )
    _run(database)
    target = _submitted(
        app_factory,
        database,
        submission_store,
        f"Chapter 1 Introduction\n{HEATING}\n\n{MALARIA}\n",
    )
    provider = ExplainingProvider()
    _run(
        database,
        AIGateway(
            provider,  # type: ignore[arg-type]
            GatewayConfiguration(max_attempts=1, retry_backoff_seconds=0),
        ),
    )

    # The coordinator sees both sources: all of the text is covered.
    coordinator = Actor(app_factory(), "coordinator")
    report = _report(coordinator, target["id"])
    assert report["status"] == "COMPLETE"
    assert report["compared_characters"] == len(HEATING) + len(MALARIA)
    assert report["coverage"] == 1.0
    assert [group["strongest_label"] for group in report["sources"]] == ["verbatim", "verbatim"]
    assert {group["pairs"][0]["source_submission_version_id"] for group in report["sources"]} == {
        visible["id"],
        hidden["id"],
    }
    for group in report["sources"]:
        explanation = group["pairs"][0]["explanation"]
        assert explanation["status"] == "COMPLETE"
        assert explanation["text"] == "Both passages report the same result in the same words."
        assert explanation["provider"] == "fake-local"
        assert explanation["advisory"] == "AI_EXPLANATION_ADVISORY_ONLY"
        assert len(explanation["citations"]) == 2
    assert len(provider.calls) == 2
    # Each call carries the two passages and the label, and nothing else.
    sent = provider.calls[0].inputs
    assert [item.reference.split(":")[0] for item in sent] == [
        "submission_version",
        "submission_version",
        "similarity_report",
    ]
    assert {sent[0].text, sent[1].text} <= {HEATING, MALARIA}
    assert "labelled this pair Verbatim" in sent[2].text

    # The owner can't see Olga's work: it is not listed, counted or explained.
    owner = Actor(app_factory(), "researcher")
    mine = _report(owner, target["id"])
    [group] = mine["sources"]
    assert group["pairs"][0]["source_submission_version_id"] == visible["id"]
    assert mine["coverage"] == round(len(HEATING) / (len(HEATING) + len(MALARIA)), 4)
    assert hidden["id"] not in json.dumps(mine)
    assert MALARIA not in json.dumps(mine)

    with database.connect() as connection:
        actions = (
            connection.execute(
                text("SELECT action FROM audit_records WHERE action LIKE 'similarity.%'")
            )
            .scalars()
            .all()
        )
    assert "similarity.explained" in actions


@pytest.mark.parametrize("cite", [(0, 2), (1,)], ids=["passage-and-label", "one-passage"])
def test_an_explanation_must_cite_both_passages(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
    cite: tuple[int, ...],
) -> None:
    document = f"Chapter 1 Introduction\n{HEATING}\n"
    _submitted(app_factory, database, submission_store, document)
    _run(database)
    target = _submitted(app_factory, database, submission_store, document)
    _run(
        database,
        AIGateway(
            ExplainingProvider(cite=cite),  # type: ignore[arg-type]
            GatewayConfiguration(max_attempts=1, retry_backoff_seconds=0),
        ),
    )

    [group] = _report(Actor(app_factory(), "researcher"), target["id"])["sources"]
    explanation = group["pairs"][0]["explanation"]
    # Not stored as an explanation: the report would claim support it doesn't have.
    assert explanation["status"] == "UNAVAILABLE"
    assert explanation["unavailable_reason"] == "invalid_output"
    assert explanation["text"] is None
    assert explanation["citations"] == []


def test_a_report_waits_for_pieces_without_using_attempts_then_reports_not_ready(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    version = _submitted(
        app_factory, database, submission_store, f"Chapter 1 Introduction\n{HEATING}\n"
    )
    relay_outbox(database, similarity_outbox_handlers(), batch_size=200)
    # A worker that only evaluates reports: the piece job is never run.
    only_reports = {
        SIMILARITY_JOB: similarity_job_handlers(
            EmbedderProvider(lambda: TEST_EMBEDDER), RerankerProvider(HashingReranker)
        )[SIMILARITY_JOB]
    }
    assert run_next_job(database, only_reports, worker_id="rm106", lease_seconds=60) == "deferred"
    with database.connect() as connection:
        job = connection.execute(
            text("SELECT status, attempts FROM background_jobs WHERE kind = :kind"),
            {"kind": SIMILARITY_JOB},
        ).one()
    assert tuple(job) == ("queued", 0)
    owner = Actor(app_factory(), "researcher")
    assert _report(owner, version["id"])["status"] == "QUEUED"

    monkeypatch.setattr(similarity_v2, "PIECES_WAIT", timedelta(0))
    later = lambda: utc_now() + timedelta(minutes=1)  # noqa: E731
    assert (
        run_next_job(database, only_reports, worker_id="rm106", lease_seconds=60, now=later)
        == "succeeded"
    )
    report = _report(owner, version["id"])
    assert report["status"] == "FAILED"
    assert report["failure"] == {
        "code": "corpus_not_ready",
        "message": "The documents to compare with are still being prepared. Rerun later.",
        "retryable": True,
    }


def test_workers_claim_only_the_job_kinds_they_run(database: Engine) -> None:
    ran: list[str] = []

    def record(_connection: Connection, job: ClaimedJob) -> None:
        ran.append(job.kind)

    with database.begin() as connection:
        for kind in ("rm106.first", "rm106.second"):
            enqueue_job(
                connection,
                kind=kind,
                payload={},
                idempotency_key=f"{kind}:{uuid4()}",
                correlation_id=uuid4(),
                now=utc_now(),
            )
    second_only: dict[str, JobHandler] = {"rm106.second": record}
    assert run_next_job(database, second_only, worker_id="b", lease_seconds=60) == "succeeded"
    assert run_next_job(database, second_only, worker_id="b", lease_seconds=60) is None
    first_only: dict[str, JobHandler] = {"rm106.first": record}
    assert run_next_job(database, first_only, worker_id="a", lease_seconds=60) == "succeeded"
    assert ran == ["rm106.second", "rm106.first"]
