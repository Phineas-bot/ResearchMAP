import logging
import os
import signal
import socket
import time
from collections.abc import Mapping
from pathlib import Path
from uuid import uuid4

from sqlalchemy import Engine

from app.documents_submissions.jobs import (
    scanner_for,
    submission_job_handlers,
    submission_outbox_handlers,
)
from app.documents_submissions.processing_jobs import (
    processing_job_handlers,
    processing_outbox_handlers,
)
from app.documents_submissions.processing_settings import ProcessingSettings
from app.documents_submissions.settings import SubmissionSettings
from app.documents_submissions.storage import SubmissionFileStore
from app.imports.jobs import import_job_handlers
from app.integrations.public import (
    AIGateway,
    AIGatewaySettings,
    DocumentParser,
    MalwareScanner,
    ScholarlyLiteratureProvider,
    ScholarlySettings,
    build_ai_gateway,
    build_scholarly_provider,
)
from app.integrations.sandboxed_documents import SandboxedDocumentParser
from app.intelligence.embeddings import (
    EmbedderProvider,
    EntailmentProvider,
    OnnxEmbedder,
    OnnxEntailment,
    OnnxReranker,
    RerankerProvider,
)
from app.intelligence.model import BASELINE_MODEL, ENTAILMENT_MODEL, RERANKER_MODEL
from app.notifications.public import notification_outbox_handlers
from app.publication.embargo import release_due_embargoes
from app.quality_integrity.jobs import compliance_job_handlers, compliance_outbox_handlers
from app.quality_integrity.similarity_jobs import (
    similarity_job_handlers,
    similarity_outbox_handlers,
)
from app.research_knowledge.assistance_jobs import assistance_job_handlers
from app.research_knowledge.graph_adapter import GraphProjector, Neo4jGraphAdapter
from app.research_knowledge.graph_jobs import graph_job_handlers, graph_outbox_handlers
from app.research_knowledge.jobs import (
    knowledge_job_handlers,
    knowledge_outbox_handlers,
    literature_job_handlers,
)
from app.research_knowledge.search_jobs import search_job_handlers, search_outbox_handlers
from app.research_knowledge.thesis_question_jobs import thesis_question_job_handlers
from app.review_supervision.submission_reviews import submission_review_outbox_handlers
from app.system.database import create_database_engine
from app.system.diagnostics import job_handlers, outbox_handlers
from app.system.observability import configure_json_logging
from app.system.readiness import build_readiness_service
from app.system.settings import RuntimeSettings
from app.system.storage import LocalObjectStorage
from app.system.work import (
    JobHandler,
    OutboxHandler,
    combine_job_handlers,
    combine_outbox_handlers,
    relay_outbox,
    run_next_job,
    utc_now,
)

logger = logging.getLogger("researchmap.worker")
running = True
MAX_JOBS_PER_CYCLE = 20


def stop_worker(_signum: int, _frame: object) -> None:
    global running
    running = False


def worker_outbox_handlers(
    processing_settings: ProcessingSettings | None = None,
) -> dict[str, OutboxHandler]:
    """Every module's subscribers; an event several modules consume reaches all of them."""
    return combine_outbox_handlers(
        outbox_handlers(),
        knowledge_outbox_handlers(),
        graph_outbox_handlers(),
        search_outbox_handlers(),
        submission_outbox_handlers(),
        processing_outbox_handlers(processing_settings),
        compliance_outbox_handlers(),
        similarity_outbox_handlers(),
        submission_review_outbox_handlers(),
        notification_outbox_handlers(),
    )


def process_available_work(
    engine: Engine,
    storage: LocalObjectStorage,
    *,
    worker_id: str,
    lease_seconds: float,
    embedders: EmbedderProvider,
    submission_store: SubmissionFileStore,
    scanner: MalwareScanner,
    parser: DocumentParser,
    processing_settings: ProcessingSettings,
    graph: GraphProjector,
    ai_gateway: AIGateway | None = None,
    rerankers: RerankerProvider | None = None,
    role: str = "all",
    entailments: EntailmentProvider | None = None,
    scholarly: ScholarlyLiteratureProvider | None = None,
) -> int:
    """Relay committed outbox events, then run eligible jobs from PostgreSQL.

    RM-106: a ``similarity`` worker runs only similarity jobs and needs the reranker; a
    ``general`` worker runs everything else, including the outbox relay; ``all`` (the
    default) does both, as a single worker always has.
    """
    processed = 0
    groups: list[Mapping[str, JobHandler]] = []
    if role in {"all", "general"}:
        # Audited embargo releases that are due (RM-071); their events relay next cycle.
        processed += release_due_embargoes(engine, now=utc_now())
        processed += relay_outbox(engine, worker_outbox_handlers(processing_settings))
        groups += [
            job_handlers(storage),
            knowledge_job_handlers(embedders),
            # Optional and external: published literature from OpenAlex (RM-115).
            literature_job_handlers(scholarly),
            search_job_handlers(embedders),
            submission_job_handlers(submission_store, scanner),
            processing_job_handlers(submission_store, parser, processing_settings),
            compliance_job_handlers(),
            graph_job_handlers(graph),
            # Optional and advisory: disabled unless configured (RM-080, RM-081).
            assistance_job_handlers(ai_gateway or AIGateway.disabled()),
            # Staged historical import files are scanned with the same scanner (RM-082).
            import_job_handlers(
                SubmissionFileStore(submission_store.root.parent / "import-staging"), scanner
            ),
        ]
    if role in {"all", "similarity"}:
        groups.append(similarity_job_handlers(embedders, rerankers, ai_gateway, entailments))
        # RM-119: thesis questions need the same embedder and reranker, so they run here.
        groups.append(
            thesis_question_job_handlers(embedders, rerankers, ai_gateway or AIGateway.disabled())
        )
    handlers = combine_job_handlers(*groups)
    for _ in range(MAX_JOBS_PER_CYCLE):
        if not running:
            break
        outcome = run_next_job(engine, handlers, worker_id=worker_id, lease_seconds=lease_seconds)
        if outcome is None:
            break
        processed += 1
    return processed


def main() -> None:
    configure_json_logging(os.getenv("LOG_LEVEL", "INFO"))
    signal.signal(signal.SIGTERM, stop_worker)
    signal.signal(signal.SIGINT, stop_worker)
    settings = RuntimeSettings.from_environment()
    heartbeat_path = Path(settings.worker_heartbeat_path)
    heartbeat_path.parent.mkdir(parents=True, exist_ok=True)
    readiness = build_readiness_service(settings)
    engine = create_database_engine(settings.database_url)
    storage = LocalObjectStorage(Path(settings.document_storage_path))
    # Uploaded versions are scanned here; settings refuse the fake scanner outside tests.
    submission_settings = SubmissionSettings.from_environment()
    submission_store = SubmissionFileStore(Path(settings.document_storage_path))
    scanner = scanner_for(submission_settings)
    processing_settings = ProcessingSettings.from_environment()
    parser = SandboxedDocumentParser(
        Path(processing_settings.request_path),
        Path(processing_settings.result_path),
        timeout_seconds=processing_settings.timeout_seconds,
        max_pages=processing_settings.max_pages,
        max_text_characters=processing_settings.max_text_characters,
        max_output_bytes=processing_settings.max_output_bytes,
    )
    worker_id = f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}"
    # The models load on first use, not at startup, so the worker reports healthy
    # while it is still reading the weights.
    model_dir = Path(settings.overlap_model_dir)
    reranker_dir = Path(settings.reranker_model_dir)
    threads = settings.model_threads
    embedders = EmbedderProvider(
        lambda: OnnxEmbedder(model_dir, threads=threads), spec=BASELINE_MODEL
    )
    rerankers = RerankerProvider(
        lambda: OnnxReranker(reranker_dir, threads=threads), spec=RERANKER_MODEL
    )
    entailment_dir = Path(settings.entailment_model_dir)
    entailments = EntailmentProvider(
        lambda: OnnxEntailment(entailment_dir, threads=threads), spec=ENTAILMENT_MODEL
    )
    graph = Neo4jGraphAdapter(
        settings.neo4j_uri,
        settings.neo4j_user,
        settings.neo4j_password,
        timeout_seconds=settings.dependency_timeout_seconds,
    )

    ai_gateway = build_ai_gateway(AIGatewaySettings.from_environment())
    scholarly = build_scholarly_provider(ScholarlySettings.from_environment())

    logger.info(
        "ResearchMAP worker started",
        extra={"worker_id": worker_id, "role": settings.worker_role},
    )
    next_heartbeat = 0.0
    while running:
        if time.monotonic() >= next_heartbeat:
            checks = readiness.check()
            heartbeat_path.touch()
            logger.info(
                "worker heartbeat",
                extra={
                    "status": "ready" if all(check.ready for check in checks) else "degraded",
                    "dependencies": {
                        check.name: "ready" if check.ready else "unavailable" for check in checks
                    },
                },
            )
            next_heartbeat = time.monotonic() + settings.worker_heartbeat_seconds
        try:
            process_available_work(
                engine,
                storage,
                worker_id=worker_id,
                lease_seconds=settings.job_lease_seconds,
                embedders=embedders,
                submission_store=submission_store,
                scanner=scanner,
                parser=parser,
                processing_settings=processing_settings,
                graph=graph,
                ai_gateway=ai_gateway,
                scholarly=scholarly,
                rerankers=rerankers,
                role=settings.worker_role,
                entailments=entailments,
            )
        except Exception as error:
            logger.warning(
                "durable work unavailable; will retry",
                extra={"error_type": type(error).__name__},
            )
        time.sleep(settings.worker_poll_seconds)
    engine.dispose()
    graph.close()
    logger.info("ResearchMAP worker stopped", extra={"worker_id": worker_id})


if __name__ == "__main__":
    main()
