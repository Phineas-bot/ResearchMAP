"""Rebuilding and reconciling the pgvector projections from PostgreSQL (RM-091)."""

# pyright: reportMissingParameterType=false, reportUnknownArgumentType=false, reportUnknownParameterType=false

import json
from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID

import pytest
from conftest import TEST_EMBEDDER
from sqlalchemy import Engine, text
from test_authorized_search import project_search, submitted_version

from app.documents_submissions.storage import SubmissionFileStore
from app.identity.public import utc_now
from app.intelligence.embeddings import Embedder, EmbedderProvider, ModelUnavailableError
from app.research_knowledge.search_cli import main
from app.research_knowledge.search_operations import (
    projection_counts,
    rebuild_search,
    reconcile_search,
)

pytestmark = pytest.mark.postgres

# Authoritative tables whose content a projection rebuild must never change.
AUTHORITATIVE = (
    "research_works",
    "submissions",
    "submission_versions",
    "submission_bindings",
    "document_processing_runs",
    "document_chunks",
    "validated_submission_metadata",
    "knowledge_index_versions",
)


def authoritative_digest(database: Engine) -> dict[str, str]:
    with database.connect() as connection:
        return {
            table: connection.execute(
                text(
                    "SELECT md5(coalesce(string_agg(md5(x::text), '' ORDER BY md5(x::text)), '')) "
                    f"FROM {table} x"
                )
            ).scalar_one()
            for table in AUTHORITATIVE
        }


def projection(database: Engine) -> list[tuple[object, ...]]:
    """The projection's content, without the row ids and times a rebuild renews."""
    with database.connect() as connection:
        return [
            tuple(row)
            for row in connection.execute(
                text(
                    "SELECT d.submission_version_id, d.source_digest, d.title, d.abstract, "
                    "d.keywords::text, d.permitted_text, d.embedding::text, s.status "
                    "FROM research_search_documents d JOIN research_search_states s "
                    "USING (submission_version_id) ORDER BY d.submission_version_id"
                )
            )
        ]


def two_versions(app_factory, database: Engine, store: SubmissionFileStore) -> list[str]:
    ids = []
    for text_value in ("Campus energy meters and demand", "Thermal sensors in lecture halls"):
        _owner, version = submitted_version(
            app_factory,
            database,
            store,
            owner_name="researcher",
            department="CS",
            text_value=text_value,
        )
        ids.append(version["id"])
        # The next version's relay would deliver this one's search events elsewhere.
        project_search(database)
    return ids


def embedders() -> EmbedderProvider:
    return EmbedderProvider(lambda: TEST_EMBEDDER)


class FailsAfter:
    """The model goes away part-way through, as an interrupted rebuild would."""

    def __init__(self, successes: int | None = None, revision: str | None = None) -> None:
        self.remaining = successes
        # A different revision stands for a newly pinned model.
        self.spec = replace(TEST_EMBEDDER.spec, revision=revision or TEST_EMBEDDER.spec.revision)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if self.remaining == 0:
            raise ModelUnavailableError("The model went away.")
        if self.remaining is not None:
            self.remaining -= 1
        return TEST_EMBEDDER.embed(texts)


def test_a_wiped_projection_is_rebuilt_identically_without_touching_authoritative_data(
    app_factory, database: Engine, people: dict[str, UUID], submission_store: SubmissionFileStore
) -> None:
    two_versions(app_factory, database, submission_store)
    with database.connect() as connection:
        assert reconcile_search(connection).in_sync
    original = projection(database)
    before = authoritative_digest(database)
    with database.begin() as connection:
        connection.execute(text("DELETE FROM research_search_documents"))
        connection.execute(text("DELETE FROM research_search_states"))
    with database.connect() as connection:
        wiped = reconcile_search(connection)
    assert not wiped.in_sync
    assert len(wiped.missing) == 2

    result = rebuild_search(database, embedders(), now=utc_now)

    assert (result.cleared, result.projected, result.skipped) == (True, 2, 0)
    with database.connect() as connection:
        assert reconcile_search(connection).in_sync
        assert projection_counts(connection)["search_states_ready"] == 2
    assert projection(database) == original
    assert authoritative_digest(database) == before

    again = rebuild_search(database, embedders(), now=utc_now)

    assert again.projected == 2
    assert projection(database) == original
    assert authoritative_digest(database) == before


def test_an_interrupted_rebuild_resumes_where_it_stopped(
    app_factory, database: Engine, people: dict[str, UUID], submission_store: SubmissionFileStore
) -> None:
    two_versions(app_factory, database, submission_store)
    original = projection(database)
    failing: Embedder = FailsAfter(successes=1)

    with pytest.raises(ModelUnavailableError):
        rebuild_search(database, EmbedderProvider(lambda: failing), now=utc_now)

    with database.connect() as connection:
        interrupted = reconcile_search(connection)
    assert len(interrupted.missing) == 1

    resumed = rebuild_search(database, embedders(), now=utc_now, resume=True)

    assert (resumed.cleared, resumed.projected, resumed.skipped) == (False, 1, 1)
    with database.connect() as connection:
        assert reconcile_search(connection).in_sync
    assert projection(database) == original


def test_resume_re_embeds_versions_projected_by_another_model(
    app_factory, database: Engine, people: dict[str, UUID], submission_store: SubmissionFileStore
) -> None:
    two_versions(app_factory, database, submission_store)
    rebuild_search(database, embedders(), now=utc_now)
    replaced: Embedder = FailsAfter(successes=1, revision="2")

    # The model changes and the next rebuild is interrupted after one version.
    with pytest.raises(ModelUnavailableError):
        rebuild_search(database, EmbedderProvider(lambda: replaced), now=utc_now, resume=True)

    with database.connect() as connection:
        mixed = reconcile_search(connection)
    assert not mixed.in_sync
    assert len(mixed.index_versions) == 2

    new_model: Embedder = FailsAfter(revision="2")
    resumed = rebuild_search(
        database, EmbedderProvider(lambda: new_model), now=utc_now, resume=True
    )

    # Only the version the new model already embedded counts as current.
    assert (resumed.projected, resumed.skipped) == (1, 1)
    with database.connect() as connection:
        repaired = reconcile_search(connection)
    assert repaired.in_sync
    assert len(repaired.index_versions) == 1


def test_reconcile_reports_each_kind_of_divergence(
    app_factory, database: Engine, people: dict[str, UUID], submission_store: SubmissionFileStore
) -> None:
    first, second = two_versions(app_factory, database, submission_store)
    with database.begin() as connection:
        connection.execute(
            text(
                "UPDATE research_search_states SET status = 'FAILED', "
                "failure_code = 'model_unavailable' WHERE submission_version_id = :id"
            ),
            {"id": first},
        )
        connection.execute(
            text(
                "UPDATE research_search_documents SET source_digest = :digest "
                "WHERE submission_version_id = :id"
            ),
            {"digest": "0" * 64, "id": second},
        )
        chunk = connection.execute(
            text("SELECT id, processing_run_id, submission_version_id FROM document_chunks LIMIT 1")
        ).one()
        index_id = connection.execute(text("SELECT id FROM knowledge_index_versions")).scalar_one()
        connection.execute(
            text(
                "INSERT INTO document_chunk_embeddings (index_version_id, chunk_id, "
                "submission_version_id, processing_run_id, text_sha256, embedding, created_at) "
                "VALUES (:index, :chunk, :version, :run, :sha, :vector, now())"
            ),
            {
                "index": index_id,
                "chunk": chunk.id,
                "version": chunk.submission_version_id,
                "run": chunk.processing_run_id,
                "sha": "f" * 64,
                "vector": str(TEST_EMBEDDER.embed(["other text"])[0]),
            },
        )

    with database.connect() as connection:
        report = reconcile_search(connection)

    assert not report.in_sync
    assert report.not_ready == (UUID(first),)
    assert report.stale == (UUID(second),)
    assert report.mismatched_chunk_embeddings == 1
    assert report.missing == ()

    rebuild_search(database, embedders(), now=utc_now)

    with database.connect() as connection:
        repaired = reconcile_search(connection)
        assert repaired.in_sync
        assert projection_counts(connection)["document_chunk_embeddings"] == 0


def test_cli_refuses_an_unconfirmed_or_unauthorized_rebuild(
    database: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    url = database.url.set(drivername="postgresql").render_as_string(hide_password=False)
    development = {"DATABASE_URL": url, "RESEARCHMAP_ENV": "development"}

    assert main(["rebuild"], development, embedders()) == 2
    assert json.loads(capsys.readouterr().out)["reason_code"] == "confirmation_required"

    # Refused before any connection, so this production credential is never used.
    production = {
        "DATABASE_URL": "postgresql://researchmap:production-secret@db/researchmap",
        "NEO4J_PASSWORD": "production-secret",
        "RESEARCHMAP_ENV": "production",
    }
    assert main(["rebuild", "--confirm-derived-rebuild"], production, embedders()) == 2
    assert json.loads(capsys.readouterr().out)["reason_code"] == "production_authorization_required"

    assert main(["rebuild", "--confirm-derived-rebuild"], development, embedders()) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "rebuilt"
    assert main(["reconcile"], development) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "in_sync"
