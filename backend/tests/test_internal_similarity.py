# pyright: reportMissingParameterType=false, reportUnknownArgumentType=false, reportUnknownParameterType=false

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, body, csrf
from conftest import TEST_EMBEDDER
from research_support import Actor, approved_work, moved
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from submission_support import open_submission, pdf_bytes, scan, submit, uploaded

from app.documents_submissions.jobs import submission_outbox_handlers
from app.documents_submissions.processing_jobs import (
    processing_job_handlers,
    processing_outbox_handlers,
)
from app.documents_submissions.public import SimilaritySource, select_similarity_members
from app.documents_submissions.storage import SubmissionFileStore
from app.integrations.documents import ExtractedDocument, ExtractedPage
from app.intelligence.embeddings import (
    EmbedderProvider,
    EntailmentProvider,
    HashingEntailment,
    HashingReranker,
    RerankerProvider,
)
from app.quality_integrity.similarity_jobs import (
    similarity_job_handlers,
    similarity_outbox_handlers,
)
from app.research_knowledge.public import (
    StoredDocumentChunk,
    exclude_approved_template_chunks,
)
from app.system.work import relay_outbox, run_next_job, utc_now

pytestmark = pytest.mark.postgres


class StubDocumentParser:
    name = "stub-parser"
    version = "1.0"
    configuration: Mapping[str, object] = {"normalization": "researchmap-text-v1"}

    def __init__(self, text_value: str) -> None:
        self.result = ExtractedDocument(
            kind="pdf",
            pages=(ExtractedPage(1, text_value),),
            text=None,
            warnings=(),
        )

    def extract(self, storage_id: str, media_type: str, request_id: str) -> ExtractedDocument:
        return self.result


def _submitted_version(
    app_factory,
    database: Engine,
    submission_store: SubmissionFileStore,
    text_value: str,
) -> tuple[Actor, dict[str, Any]]:
    work_id = approved_work(app_factory)
    assert relay_outbox(database, submission_outbox_handlers(), batch_size=200) >= 1
    owner = Actor(app_factory(), "researcher")
    moved(owner, work_id, "START_DRAFT_SUBMISSION", 0)
    submission_id = open_submission(owner, work_id)
    version = uploaded(owner, submission_id, pdf_bytes(text_value))
    assert scan(database, submission_store) == ["succeeded"]
    assert relay_outbox(database, processing_outbox_handlers(), batch_size=200) >= 1
    assert (
        run_next_job(
            database,
            processing_job_handlers(submission_store, StubDocumentParser(text_value)),
            worker_id="rm042-processing",
            lease_seconds=60,
        )
        == "succeeded"
    )
    response = submit(owner, submission_id, version["id"], "SUBMIT_DRAFT", 1)
    assert response.status_code == 201, response.text
    return owner, version


def _handlers():
    return similarity_job_handlers(
        EmbedderProvider(lambda: TEST_EMBEDDER),
        RerankerProvider(HashingReranker),
        entailments=EntailmentProvider(HashingEntailment),
    )


def _run_similarity(database: Engine) -> None:
    """Run similarity work until idle. A report that ran before its pieces were ready
    deferred itself, so later passes look a minute ahead (RM-106)."""
    relay_outbox(database, similarity_outbox_handlers(), batch_size=200)
    handlers = _handlers()
    for minutes in range(4):
        clock = lambda minutes=minutes: utc_now() + timedelta(minutes=minutes)  # noqa: E731
        while (
            run_next_job(
                database,
                handlers,
                worker_id="rm042-similarity",
                lease_seconds=60,
                now=clock,
            )
            is not None
        ):
            pass


def test_corpus_policy_excludes_target_same_document_and_other_faculty() -> None:
    target = SimilaritySource(
        submission_version_id=uuid4(),
        submission_id=uuid4(),
        research_work_id=uuid4(),
        faculty_id=uuid4(),
        source_sha256="a" * 64,
        processing_run_id=uuid4(),
        text_sha256="b" * 64,
        submitted_at=datetime.now(UTC),
    )
    same_version = target
    same_document = replace(target, submission_version_id=uuid4(), processing_run_id=uuid4())
    other_faculty = replace(
        target,
        submission_version_id=uuid4(),
        submission_id=uuid4(),
        faculty_id=uuid4(),
    )
    eligible = replace(
        target,
        submission_version_id=uuid4(),
        submission_id=uuid4(),
        processing_run_id=uuid4(),
    )
    corpus = select_similarity_members(
        target, [same_version, same_document, other_faculty, eligible]
    )
    assert corpus.members == (eligible,)
    assert corpus.same_document_exclusions == 1


def test_approved_template_chunks_are_excluded_by_versioned_hash() -> None:
    template = StoredDocumentChunk(
        id=uuid4(),
        processing_run_id=uuid4(),
        submission_version_id=uuid4(),
        ordinal=1,
        text="Institutional cover page",
        text_sha256="a" * 64,
        source_kind="pdf_page",
        page_number=1,
        start_offset=0,
        end_offset=24,
    )
    evidence = replace(template, id=uuid4(), ordinal=2, text_sha256="b" * 64)
    kept, excluded = exclude_approved_template_chunks([template, evidence], frozenset({"a" * 64}))
    assert kept == [evidence]
    assert excluded == 1


def test_submitted_complete_versions_create_explainable_report_and_rerun_history(
    app_factory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    _owner, source = _submitted_version(
        app_factory,
        database,
        submission_store,
        "Solar microgrid reliability methods and household energy demand",
    )
    _run_similarity(database)
    owner, target = _submitted_version(
        app_factory,
        database,
        submission_store,
        "Solar microgrid reliability methods for household energy demand",
    )
    _run_similarity(database)

    response = owner.client.get(f"{API}/submission-versions/{target['id']}/similarity-reports")
    assert response.status_code == 200, response.text
    report = body(response)["items"][0]
    assert report["status"] == "COMPLETE"
    assert report["submission_version_id"] == target["id"]
    assert report["algorithm_version"] == "submission-paraphrase-v2"
    assert set(report["configuration"]["thresholds"]) == {
        "verbatim_overlap",
        "paraphrase_score",
        "entailment_score",
        "related_cosine",
    }
    assert report["corpus"]["definition"] == "faculty-submitted-active-chunks-v1"
    assert report["corpus"]["exclusions"]["target_version"] == 1
    assert len(report["corpus"]["digest"]) == 64
    assert report["matches"] == []
    sentence = "Solar microgrid reliability methods for household energy demand"
    assert report["compared_characters"] == len(sentence)
    # The one sentence matches the other project almost word for word: all of it covered.
    assert report["coverage"] == 1.0
    assert report["coverage_by_label"] == {"verbatim": 1.0, "paraphrase": 0.0}
    [group] = report["sources"]
    assert group["strongest_label"] == "verbatim"
    assert group["same_research_work"] is False
    assert group["title"]
    assert group["research_type"] == "BSC_PROJECT"
    [pair] = group["pairs"]
    assert pair["source_submission_version_id"] == source["id"]
    assert pair["label"] == "verbatim"
    assert pair["word_overlap"] > 0.8
    assert pair["target_text"] == sentence
    assert pair["target_location"] == {
        "page_number": 1,
        "start_offset": 0,
        "end_offset": len(sentence),
    }
    assert pair["source_location"]["page_number"] == 1
    assert pair["explanation"] is None  # AI is disabled here.
    assert set(report["stage_timings"]) >= {"total_ms", "candidates", "confirmed_pairs"}
    assert body(response)["advisory"] == "HUMAN_REVIEW_EVIDENCE_NOT_MISCONDUCT_DECISION"

    rerun = owner.client.post(
        f"{API}/submission-versions/{target['id']}/similarity-runs",
        headers=csrf(owner.me) | {"Idempotency-Key": "similarity-rerun-1"},
    )
    assert rerun.status_code == 202, rerun.text
    replay = owner.client.post(
        f"{API}/submission-versions/{target['id']}/similarity-runs",
        headers=csrf(owner.me) | {"Idempotency-Key": "similarity-rerun-1"},
    )
    assert replay.status_code == 200
    assert body(replay)["id"] == body(rerun)["id"]
    assert body(rerun)["rerun_of_report_id"] == report["id"]
    _run_similarity(database)
    history = body(
        owner.client.get(f"{API}/submission-versions/{target['id']}/similarity-reports")
    )["items"]
    assert [item["status"] for item in history] == ["COMPLETE", "COMPLETE"]
    assert history[1]["id"] == report["id"]

    outsider = Actor(app_factory(), "admin").act_as("system_administrator")
    hidden = outsider.client.get(f"{API}/submission-versions/{target['id']}/similarity-reports")
    assert hidden.status_code == 404

    with pytest.raises(DBAPIError), database.begin() as connection:
        connection.execute(
            text("UPDATE similarity_reports SET status = 'QUEUED' WHERE id = :id"),
            {"id": report["id"]},
        )


def test_worker_recheck_uses_sanitized_failure_without_source_content(
    app_factory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    owner, target = _submitted_version(
        app_factory, database, submission_store, "Sensitive extracted document content"
    )
    assert relay_outbox(database, similarity_outbox_handlers(), batch_size=200) >= 1
    with database.begin() as connection:
        connection.execute(
            text(
                "UPDATE similarity_reports SET input_digest = :digest "
                "WHERE submission_version_id = :version_id"
            ),
            {"version_id": target["id"], "digest": "0" * 64},
        )
    handlers = _handlers()
    assert (
        run_next_job(
            database,
            handlers,
            worker_id="rm042-recheck",
            lease_seconds=60,
        )
        == "succeeded"
    )
    report = body(owner.client.get(f"{API}/submission-versions/{target['id']}/similarity-reports"))[
        "items"
    ][0]
    assert report["status"] == "FAILED"
    assert report["failure"] == {
        "code": "source_changed",
        "message": "The exact source extraction is no longer available.",
        "retryable": False,
    }
    assert "Sensitive" not in str(report["failure"])
