import logging
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from sqlalchemy import Engine
from starlette.concurrency import run_in_threadpool

from app.agents.routes import router as agent_router
from app.agents.server import AgentGateway
from app.agents.settings import AgentAccessSettings
from app.collaboration_recognition.collaboration_routes import router as collaboration_router
from app.collaboration_recognition.routes import router as collaboration_recognition_router
from app.documents_submissions.processing_routes import router as processing_router
from app.documents_submissions.processing_settings import ProcessingSettings
from app.documents_submissions.routes import router as documents_submissions_router
from app.documents_submissions.settings import SubmissionSettings
from app.documents_submissions.storage import SubmissionFileStore
from app.documents_submissions.submission_routes import router as submission_versions_router
from app.governance_audit.routes import router as governance_audit_router
from app.identity.admin_routes import router as identity_admin_router
from app.identity.email_sign_in import EmailSignInSettings
from app.identity.password_reset import PasswordResetSettings
from app.identity.routes import router as identity_router
from app.imports.routes import router as imports_router
from app.integrations.public import (
    AIGateway,
    AIGatewaySettings,
    GitHubRepositoryProvider,
    MailSender,
    MailSettings,
    RepositoryProvider,
    ScholarlyLiteratureProvider,
    ScholarlySettings,
    build_ai_gateway,
    build_mail_sender,
    build_scholarly_provider,
)
from app.intelligence.embeddings import (
    EmbedderProvider,
    ModelUnavailableError,
    OnnxEmbedder,
)
from app.intelligence.model import BASELINE_MODEL, ModelSpec
from app.notifications.routes import router as notifications_router
from app.organization.routes import router as organization_router
from app.publication.public_routes import router as public_research_router
from app.publication.routes import router as publication_router
from app.quality_integrity.routes import router as quality_integrity_router
from app.quality_integrity.similarity_routes import router as similarity_router
from app.research_knowledge.assistance_routes import router as ai_assistance_router
from app.research_knowledge.classification_routes import router as classification_router
from app.research_knowledge.coverage_routes import router as research_coverage_router
from app.research_knowledge.discovery_routes import router as research_discovery_router
from app.research_knowledge.graph_adapter import GraphStore
from app.research_knowledge.help_routes import router as help_router
from app.research_knowledge.literature_routes import router as literature_router
from app.research_knowledge.routes import router as research_knowledge_router
from app.research_knowledge.search_routes import router as research_search_router
from app.research_knowledge.taxonomy_routes import router as taxonomy_router
from app.research_knowledge.thesis_question_routes import router as thesis_question_router
from app.research_lifecycle.routes import router as research_lifecycle_router
from app.research_lifecycle.team_routes import router as research_teams_router
from app.research_lifecycle.work_routes import router as research_works_router
from app.review_supervision.review_routes import router as submission_reviews_router
from app.review_supervision.routes import router as review_supervision_router
from app.submission_flow.routes import router as submission_flow_router
from app.system.database import create_database_engine
from app.system.problems import ProblemResponse, install_problem_handling
from app.system.readiness import ReadinessService, build_readiness_service
from app.system.routes import router as system_router
from app.system.settings import ConfigurationError, RuntimeSettings
from app.system.user_guide import router as user_guide_router

NON_PRODUCTION_ENVIRONMENTS = frozenset({"development", "test"})
LOGGER = logging.getLogger("researchmap.api")


def load_search_model(provider: EmbedderProvider) -> None:
    """Load the search model before serving, so no search pays for it (RM-096 D3).

    A failure is logged, not raised: search then matches words only and says why.
    """
    started = time.perf_counter()
    try:
        embedder = provider.get()
    except ModelUnavailableError as error:
        LOGGER.warning(
            # Shown even before logging is configured; the reason names no path or secret.
            "search model unavailable, so search matches words only: %s",
            error,
        )
        return
    LOGGER.info(
        "search model loaded",
        extra={
            "model": embedder.spec.name,
            "load_ms": round((time.perf_counter() - started) * 1000),
        },
    )


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncGenerator[None]:
    await run_in_threadpool(load_search_model, app.state.search_embedders)
    gateway: AgentGateway | None = app.state.agent_gateway
    if gateway is None:
        yield
        return
    # RM-098: the MCP transport's task group lives as long as the application.
    async with gateway.run():
        yield


def create_app(
    readiness_service: ReadinessService | None = None,
    database_engine: Engine | None = None,
    settings: RuntimeSettings | None = None,
    overlap_model: ModelSpec | None = None,
    repository_provider: RepositoryProvider | None = None,
    submission_settings: SubmissionSettings | None = None,
    submission_store: SubmissionFileStore | None = None,
    processing_settings: ProcessingSettings | None = None,
    search_embedders: EmbedderProvider | None = None,
    graph_store: GraphStore | None = None,
    ai_gateway: AIGateway | None = None,
    import_staging_store: SubmissionFileStore | None = None,
    email_sign_in: EmailSignInSettings | None = None,
    password_reset: PasswordResetSettings | None = None,
    mail_sender: MailSender | None = None,
    agent_access: AgentAccessSettings | None = None,
    scholarly_provider: ScholarlyLiteratureProvider | None = None,
    scholarly_settings: ScholarlySettings | None = None,
) -> FastAPI:
    runtime = settings or RuntimeSettings.from_environment()
    app = FastAPI(
        title="ResearchMAP API",
        version="0.1.0",
        lifespan=_lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        responses={
            400: {"model": ProblemResponse, "description": "Invalid request"},
            401: {"model": ProblemResponse, "description": "Authentication required"},
            403: {"model": ProblemResponse, "description": "Not permitted"},
            404: {"model": ProblemResponse, "description": "Resource not found"},
            409: {"model": ProblemResponse, "description": "Conflict with current state"},
            422: {"model": ProblemResponse, "description": "Validation failed"},
            500: {"model": ProblemResponse, "description": "Unexpected server error"},
        },
    )
    install_problem_handling(app)
    app.state.readiness_service = readiness_service or build_readiness_service(runtime)
    app.state.runtime_settings = runtime
    app.state.graph_store = graph_store
    # Engines connect lazily, so creating the app does not require a live database.
    app.state.database_engine = database_engine or create_database_engine(runtime.database_url)
    app.state.secure_cookies = runtime.environment not in NON_PRODUCTION_ENVIRONMENTS
    # The model the worker runs; checks made with another are shown as out of date.
    app.state.overlap_model = overlap_model or BASELINE_MODEL
    app.state.repository_provider = repository_provider or GitHubRepositoryProvider(
        token=runtime.github_token,
        timeout_seconds=runtime.dependency_timeout_seconds,
    )
    # Upload limits, and where submitted files are kept (RM-031).
    app.state.submission_settings = submission_settings or SubmissionSettings.from_environment()
    app.state.submission_store = submission_store or SubmissionFileStore(
        Path(runtime.document_storage_path)
    )
    # Staged historical import files (RM-082): beside, never inside, the submission store,
    # so storage reconciliation never sees an unreferenced staged file.
    app.state.import_staging_store = import_staging_store or SubmissionFileStore(
        app.state.submission_store.root.parent / "import-staging"
    )
    app.state.processing_settings = processing_settings or ProcessingSettings.from_environment()
    app.state.search_embedders = search_embedders or EmbedderProvider(
        lambda: OnnxEmbedder(Path(runtime.overlap_model_dir), threads=runtime.model_threads),
        spec=BASELINE_MODEL,
    )
    # Optional and advisory (RM-080): disabled unless configured, and its provider is only
    # contacted when a caller runs a task, so an absent model never blocks startup.
    app.state.ai_gateway = ai_gateway or build_ai_gateway(AIGatewaySettings.from_environment())
    # University-email sign-in (RM-094): off unless EMAIL_SIGN_IN_DOMAINS is set, and then
    # it needs a mail server, so a misconfiguration stops startup instead of sign-in.
    app.state.email_sign_in = email_sign_in or EmailSignInSettings.from_environment()
    # Self-service password reset (RM-104): on when PUBLIC_BASE_URL says where links point
    # and a mail server is configured.
    app.state.password_reset = password_reset or PasswordResetSettings.from_environment()
    if mail_sender is None:
        mail_settings = MailSettings.from_environment(environment=runtime.environment)
        if app.state.email_sign_in.enabled and not mail_settings.configured:
            raise ConfigurationError(
                "Invalid email sign-in configuration:\n- EMAIL_SIGN_IN_DOMAINS needs "
                "SMTP_HOST and MAIL_FROM"
            )
        app.state.password_reset = app.state.password_reset.requiring_mail(mail_settings.configured)
        mail_sender = build_mail_sender(mail_settings)
    app.state.mail_sender = mail_sender
    # User-directed agent access (RM-098, ADR-016): off unless AGENT_ACCESS_ENABLED is set.
    app.state.agent_access = agent_access or AgentAccessSettings.from_environment()
    # Published literature from OpenAlex (RM-115, ADR-019): off unless SCHOLARLY_PROVIDER is set.
    app.state.scholarly_provider = scholarly_provider or build_scholarly_provider(
        scholarly_settings or ScholarlySettings.from_environment()
    )
    app.include_router(system_router, prefix="/api/v1/system", tags=["system"])
    app.include_router(user_guide_router, prefix="/api/v1", tags=["user guide"])
    app.include_router(identity_router, prefix="/api/v1", tags=["identity"])
    app.include_router(notifications_router, prefix="/api/v1", tags=["notifications"])
    app.include_router(governance_audit_router, prefix="/api/v1", tags=["governance audit"])
    app.include_router(identity_admin_router, prefix="/api/v1", tags=["identity administration"])
    app.include_router(organization_router, prefix="/api/v1", tags=["organization"])
    app.include_router(publication_router, prefix="/api/v1", tags=["publication"])
    # Anonymous: built only from approved PublicationRecords (RM-071).
    app.include_router(public_research_router, prefix="/api/v1/public", tags=["public research"])
    app.include_router(research_lifecycle_router, prefix="/api/v1", tags=["proposals"])
    app.include_router(research_knowledge_router, prefix="/api/v1", tags=["related work"])
    app.include_router(literature_router, prefix="/api/v1", tags=["published literature"])
    app.include_router(help_router, prefix="/api/v1", tags=["help assistant"])
    app.include_router(thesis_question_router, prefix="/api/v1", tags=["thesis questions"])
    app.include_router(research_search_router, prefix="/api/v1", tags=["research search"])
    app.include_router(ai_assistance_router, prefix="/api/v1", tags=["AI assistance"])
    app.include_router(research_discovery_router, prefix="/api/v1", tags=["research discovery"])
    app.include_router(research_coverage_router, prefix="/api/v1", tags=["research coverage"])
    app.include_router(taxonomy_router, prefix="/api/v1", tags=["taxonomy"])
    app.include_router(classification_router, prefix="/api/v1", tags=["research classification"])
    app.include_router(review_supervision_router, prefix="/api/v1", tags=["decisions"])
    app.include_router(submission_reviews_router, prefix="/api/v1", tags=["submission reviews"])
    app.include_router(research_works_router, prefix="/api/v1", tags=["research works"])
    app.include_router(imports_router, prefix="/api/v1", tags=["historical import"])
    app.include_router(research_teams_router, prefix="/api/v1", tags=["research teams"])
    app.include_router(
        documents_submissions_router, prefix="/api/v1", tags=["outputs and submissions"]
    )
    app.include_router(
        submission_versions_router, prefix="/api/v1", tags=["outputs and submissions"]
    )
    app.include_router(processing_router, prefix="/api/v1", tags=["document processing"])
    app.include_router(
        quality_integrity_router, prefix="/api/v1", tags=["standards and compliance"]
    )
    app.include_router(similarity_router, prefix="/api/v1", tags=["internal similarity"])
    app.include_router(submission_flow_router, prefix="/api/v1", tags=["outputs and submissions"])
    app.include_router(
        collaboration_recognition_router,
        prefix="/api/v1",
        tags=["repository integrations"],
    )
    app.include_router(
        collaboration_router, prefix="/api/v1", tags=["collaboration and recognition"]
    )
    app.include_router(agent_router, prefix="/api/v1", tags=["agent access"])
    # The MCP endpoint and the OAuth routes are added last, after every API route they call.
    app.state.agent_gateway = None
    if app.state.agent_access.enabled:
        gateway = AgentGateway(app, app.state.database_engine, app.state.agent_access)
        gateway.mount()
        app.state.agent_gateway = gateway
    return app


app = create_app()
