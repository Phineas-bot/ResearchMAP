import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from math import isfinite
from pathlib import PurePosixPath, PureWindowsPath
from urllib.parse import urlsplit

# RM-106: similarity workers run only similarity jobs, a general worker the rest, and
# "all" (the default, a single worker) everything.
WORKER_ROLES = frozenset({"all", "general", "similarity"})


class ConfigurationError(ValueError):
    """Raised when runtime configuration is unsafe or malformed."""


def _is_absolute_path(value: str) -> bool:
    return PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute()


def _parse_duration(
    name: str,
    value: str,
    maximum: float,
    errors: list[str],
) -> float:
    try:
        parsed = float(value)
    except ValueError:
        errors.append(f"{name} must be a number")
        return 0.0
    if not isfinite(parsed) or not 0 < parsed <= maximum:
        errors.append(f"{name} must be greater than 0 and at most {maximum:g}")
    return parsed


@dataclass(frozen=True, slots=True)
class RuntimeSettings:
    environment: str
    database_url: str
    neo4j_uri: str
    neo4j_user: str
    neo4j_password: str
    document_storage_path: str
    dependency_timeout_seconds: float
    worker_heartbeat_path: str
    worker_heartbeat_seconds: float
    worker_poll_seconds: float
    job_lease_seconds: float
    overlap_model_dir: str
    github_token: str | None = field(repr=False)
    # RM-106: the reranker, threads per model session, and which jobs this worker runs.
    reranker_model_dir: str = "/opt/models/bge-reranker-v2-m3"
    entailment_model_dir: str = "/opt/models/mdeberta-xnli"
    model_threads: int | None = None
    worker_role: str = "all"

    @classmethod
    def from_environment(
        cls,
        environ: Mapping[str, str] | None = None,
    ) -> "RuntimeSettings":
        values = os.environ if environ is None else environ
        environment = values.get("RESEARCHMAP_ENV", "development").strip().lower()
        database_url = values.get(
            "DATABASE_URL",
            "postgresql://researchmap:researchmap-local-only@postgres:5432/researchmap",
        ).strip()
        neo4j_uri = values.get("NEO4J_URI", "bolt://neo4j:7687").strip()
        neo4j_user = values.get("NEO4J_USER", "neo4j").strip()
        neo4j_password = values.get("NEO4J_PASSWORD", "researchmap-local-only")
        document_storage_path = values.get(
            "DOCUMENT_STORAGE_PATH", "/var/lib/researchmap/documents"
        ).strip()
        timeout_value = values.get("DEPENDENCY_TIMEOUT_SECONDS", "2").strip()
        worker_heartbeat_path = values.get("WORKER_HEARTBEAT_PATH", "/tmp/worker/heartbeat").strip()
        heartbeat_value = values.get("WORKER_HEARTBEAT_SECONDS", "10").strip()
        poll_value = values.get("WORKER_POLL_SECONDS", "2").strip()
        lease_value = values.get("JOB_LEASE_SECONDS", "60").strip()
        overlap_model_dir = values.get("OVERLAP_MODEL_DIR", "/opt/models/bge-m3").strip()
        reranker_model_dir = values.get(
            "RERANKER_MODEL_DIR", "/opt/models/bge-reranker-v2-m3"
        ).strip()
        entailment_model_dir = values.get(
            "ENTAILMENT_MODEL_DIR", "/opt/models/mdeberta-xnli"
        ).strip()
        threads_value = values.get("MODEL_THREADS", "").strip()
        worker_role = values.get("WORKER_ROLE", "all").strip().lower()
        github_token = values.get("GITHUB_TOKEN", "").strip() or None

        errors: list[str] = []
        if environment not in {"development", "test", "production"}:
            errors.append("RESEARCHMAP_ENV must be development, test, or production")
        parsed_database_url = urlsplit(database_url)
        if parsed_database_url.scheme not in {"postgres", "postgresql"}:
            errors.append("DATABASE_URL must use a PostgreSQL URL")
        if urlsplit(neo4j_uri).scheme not in {"bolt", "bolt+s", "neo4j", "neo4j+s"}:
            errors.append("NEO4J_URI must use a Bolt or Neo4j URL")
        if not neo4j_user:
            errors.append("NEO4J_USER must not be empty")
        if not neo4j_password:
            errors.append("NEO4J_PASSWORD must not be empty")
        if not _is_absolute_path(document_storage_path):
            errors.append("DOCUMENT_STORAGE_PATH must be absolute")
        if not _is_absolute_path(worker_heartbeat_path):
            errors.append("WORKER_HEARTBEAT_PATH must be absolute")
        if not _is_absolute_path(overlap_model_dir):
            errors.append("OVERLAP_MODEL_DIR must be absolute")
        if not _is_absolute_path(reranker_model_dir):
            errors.append("RERANKER_MODEL_DIR must be absolute")
        if not _is_absolute_path(entailment_model_dir):
            errors.append("ENTAILMENT_MODEL_DIR must be absolute")
        model_threads: int | None = None
        if threads_value:
            if threads_value.isdigit() and 1 <= int(threads_value) <= 64:
                model_threads = int(threads_value)
            else:
                errors.append("MODEL_THREADS must be a whole number from 1 to 64")
        if worker_role not in WORKER_ROLES:
            errors.append("WORKER_ROLE must be all, general or similarity")

        dependency_timeout_seconds = _parse_duration(
            "DEPENDENCY_TIMEOUT_SECONDS", timeout_value, 60, errors
        )
        worker_heartbeat_seconds = _parse_duration(
            "WORKER_HEARTBEAT_SECONDS", heartbeat_value, 300, errors
        )
        worker_poll_seconds = _parse_duration("WORKER_POLL_SECONDS", poll_value, 60, errors)
        job_lease_seconds = _parse_duration("JOB_LEASE_SECONDS", lease_value, 3600, errors)

        if environment == "production":
            if parsed_database_url.password is None:
                errors.append("DATABASE_URL must include a production credential")
            if "researchmap-local-only" in database_url:
                errors.append("DATABASE_URL contains a development-only credential")
            if neo4j_password == "researchmap-local-only":
                errors.append("NEO4J_PASSWORD contains a development-only credential")

        if errors:
            details = "\n".join(f"- {error}" for error in errors)
            raise ConfigurationError(f"Invalid ResearchMAP configuration:\n{details}")

        return cls(
            environment=environment,
            database_url=database_url,
            neo4j_uri=neo4j_uri,
            neo4j_user=neo4j_user,
            neo4j_password=neo4j_password,
            document_storage_path=document_storage_path,
            dependency_timeout_seconds=dependency_timeout_seconds,
            worker_heartbeat_path=worker_heartbeat_path,
            worker_heartbeat_seconds=worker_heartbeat_seconds,
            worker_poll_seconds=worker_poll_seconds,
            job_lease_seconds=job_lease_seconds,
            overlap_model_dir=overlap_model_dir,
            github_token=github_token,
            reranker_model_dir=reranker_model_dir,
            entailment_model_dir=entailment_model_dir,
            model_threads=model_threads,
            worker_role=worker_role,
        )
