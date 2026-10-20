import os
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from api_support import PASSWORD
from fastapi.testclient import TestClient
from sqlalchemy import Engine, RowMapping, Table, select, text

from app.agents.settings import AgentAccessSettings
from app.documents_submissions.processing_settings import ProcessingSettings
from app.documents_submissions.settings import SubmissionSettings
from app.documents_submissions.storage import SubmissionFileStore
from app.documents_submissions.tables import requirement_corrections, submission_requirements
from app.identity.cli import seed_demo
from app.identity.email_sign_in import EmailSignInSettings
from app.identity.password_reset import PasswordResetSettings
from app.identity.public import utc_now
from app.identity.tables import users
from app.integrations.mail import UnconfiguredMailSender
from app.integrations.public import (
    AIGateway,
    MailSender,
    ScholarlyLiteratureProvider,
    ScholarlySettings,
)
from app.intelligence.embeddings import EmbedderProvider, HashingEmbedder
from app.main import create_app
from app.research_knowledge.graph_adapter import GraphStore
from app.research_lifecycle.tables import (
    workflow_stages,
    workflow_templates,
    workflow_transition_evidence,
    workflow_transitions,
)
from app.system.database import create_database_engine
from app.system.readiness import ReadinessService

BACKEND_ROOT = Path(__file__).resolve().parents[1]
# Tests never load the real model: this deterministic stand-in embeds instead.
TEST_EMBEDDER = HashingEmbedder()


@pytest.fixture(scope="session")
def postgres_engine() -> Iterator[Engine]:
    """A migrated PostgreSQL database dedicated to tests.

    Set TEST_DATABASE_URL to run PostgreSQL tests. With
    RESEARCHMAP_REQUIRE_POSTGRES_TESTS=1 a missing database fails instead of skipping.
    """
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        if os.getenv("RESEARCHMAP_REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("TEST_DATABASE_URL is required for PostgreSQL tests")
        pytest.skip("TEST_DATABASE_URL is not set")
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    engine = create_database_engine(database_url)
    # Earlier runs leave rows behind. Downgrades refuse to discard submitted or decided
    # proposals, so empty the tables before the downgrade and upgrade round trip.
    with engine.begin() as connection:
        leftover = connection.execute(
            text(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
                " AND tablename <> 'alembic_version'"
            )
        ).scalars()
        names = ", ".join(f'"{name}"' for name in leftover)
        if names:
            connection.execute(text(f"TRUNCATE {names} CASCADE"))
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    with engine.connect() as connection:
        for table in SEEDED_WORKFLOWS:
            SEEDED_ROWS[table.name] = list(connection.execute(select(table)).mappings())
    yield engine
    engine.dispose()


# Workflow templates are reference data seeded by migration. Tests may add versions, and a
# used version can never be changed or deleted, so each test starts from the seeded rows.
SEEDED_WORKFLOWS: tuple[Table, ...] = (
    workflow_templates,
    workflow_stages,
    workflow_transitions,
    workflow_transition_evidence,
    submission_requirements,
    requirement_corrections,
)
SEEDED_ROWS: dict[str, list[RowMapping]] = {}


@pytest.fixture
def database(postgres_engine: Engine) -> Engine:
    with postgres_engine.begin() as connection:
        # Roles are reference data seeded by migration and are kept. TRUNCATE skips the
        # row triggers that keep workflow history and template versions immutable.
        connection.execute(
            text(
                "TRUNCATE agent_actions, agent_tokens, agent_authorization_codes, "
                "agent_connections, agent_authorization_requests, agent_clients, "
                "import_approvals, import_reconciliations, import_records, "
                "import_batches, "
                "ai_assistance_reports, notification_deliveries, "
                "notification_preferences, notifications, "
                "publication_embargo_releases, publication_withdrawals, "
                "publication_record_research_areas, publication_record_authors, "
                "publication_request_research_areas, publication_request_authors, "
                "publication_records, publication_decisions, "
                "publication_requests, recognitions, collaboration_request_transitions, "
                "collaboration_request_revisions, collaboration_requests, "
                "graph_projection_states, research_relationships, "
                "research_work_technologies, technologies, "
                "research_work_areas, research_areas, research_search_states, "
                "research_search_documents, "
                "submission_review_decisions, submission_review_cases, "
                "similarity_explanations, similarity_piece_matches, similarity_piece_vectors, "
                "similarity_pieces, similarity_piece_runs, "
                "similarity_matches, similarity_reports, similarity_corpus_versions, "
                "compliance_findings, compliance_runs, standard_activations, "
                "standard_versions, standard_profiles, "
                "validated_submission_metadata, metadata_decisions, "
                "metadata_candidate_supersessions, metadata_candidates, "
                "document_chunk_embeddings, document_chunks, extracted_references, "
                "extracted_sections, "
                "document_processing_texts, document_processing_runs, "
                "submission_bindings, submission_version_scans, submission_versions, "
                "workflow_transition_evidence, repository_metadata, repository_links, "
                "research_outputs, submissions, requirement_corrections, "
                "submission_requirements, "
                "team_commands, work_assignments, research_participants, "
                "workflow_history, workflow_instances, workflow_transitions, "
                "workflow_stages, workflow_templates, "
                "research_works, proposal_decisions, "
                "help_answers, help_questions, thesis_questions, "
                "literature_search_results, literature_searches, "
                "proposal_overlap_matches, proposal_overlap_analyses, "
                "proposal_text_embeddings, knowledge_index_versions, "
                "proposal_versions, research_proposals, background_jobs, "
                "outbox_events, stored_objects, audit_records, auth_sessions, email_sign_in_codes, "
                "password_reset_tokens, "
                "rm100_reviewer_grants, researcher_profiles, user_roles, users, "
                "semesters, academic_periods, "
                "departments, faculties"
            )
        )
        for table in SEEDED_WORKFLOWS:
            connection.execute(table.insert(), [dict(row) for row in SEEDED_ROWS[table.name]])
    return postgres_engine


@pytest.fixture
def people(database: Engine) -> dict[str, UUID]:
    """Seed the demo institution; maps each user's email local part to their id."""
    with database.begin() as connection:
        seed_demo(connection, password=PASSWORD, now=utc_now())
    with database.connect() as connection:
        rows = connection.execute(select(users.c.email, users.c.id)).all()
    return {email.split("@")[0]: user_id for email, user_id in rows}


AppFactory = Callable[..., TestClient]
# Small limits so size, rate and quota rules are quick to reach in tests.
TEST_SUBMISSION_SETTINGS = SubmissionSettings(
    max_bytes=256 * 1024,
    uploads_per_hour=8,
    work_quota_bytes=1024 * 1024,
    scanner="fake",
)
TEST_PROCESSING_SETTINGS = ProcessingSettings(
    chunk_characters=1200,
    automatic_attempts=3,
    user_retry_limit=3,
    retry_cooldown_seconds=0,
)


@pytest.fixture
def word_uploads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Accept Word uploads as before RM-103, to create the Word versions that still exist.

    New uploads are PDF only; tests use this to check that earlier Word versions stay
    readable and downloadable, and that the Word structure checks still hold.
    """
    monkeypatch.setattr(
        sys.modules[__name__],
        "TEST_SUBMISSION_SETTINGS",
        replace(TEST_SUBMISSION_SETTINGS, allowed_kinds=("pdf", "docx")),
    )


@pytest.fixture
def submission_store(tmp_path: Path) -> SubmissionFileStore:
    """Each test's own document storage for submitted files."""
    return SubmissionFileStore(tmp_path / "documents")


@pytest.fixture
def app_factory(database: Engine, submission_store: SubmissionFileStore) -> Iterator[AppFactory]:
    """Independent clients (separate cookie jars) against one migrated database."""
    clients: list[TestClient] = []

    def make(
        *,
        graph_store: GraphStore | None = None,
        ai_gateway: AIGateway | None = None,
        email_sign_in: EmailSignInSettings | None = None,
        password_reset: PasswordResetSettings | None = None,
        mail_sender: MailSender | None = None,
        search_embedders: EmbedderProvider | None = None,
        agent_access: AgentAccessSettings | None = None,
        scholarly_provider: ScholarlyLiteratureProvider | None = None,
    ) -> TestClient:
        # Agent access needs a localhost origin: the SDK accepts plain http only there.
        base_url = agent_access.base_url if agent_access is not None else "http://testserver"
        client = TestClient(
            create_app(
                readiness_service=ReadinessService(checkers=[]),
                database_engine=database,
                overlap_model=TEST_EMBEDDER.spec,
                submission_settings=TEST_SUBMISSION_SETTINGS,
                submission_store=submission_store,
                processing_settings=TEST_PROCESSING_SETTINGS,
                search_embedders=search_embedders or EmbedderProvider(lambda: TEST_EMBEDDER),
                graph_store=graph_store,
                ai_gateway=ai_gateway,
                email_sign_in=email_sign_in or EmailSignInSettings(),
                password_reset=password_reset or PasswordResetSettings(),
                mail_sender=mail_sender or UnconfiguredMailSender(),
                agent_access=agent_access or AgentAccessSettings(),
                # Off unless a test supplies a provider: tests never reach the network.
                scholarly_provider=scholarly_provider,
                scholarly_settings=ScholarlySettings(),
            ),
            base_url=base_url,
        )
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.close()


@pytest.fixture
def client(app_factory: AppFactory) -> TestClient:
    return app_factory()
