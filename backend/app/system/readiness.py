from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.system.settings import RuntimeSettings


@dataclass(frozen=True, slots=True)
class DependencyCheck:
    name: str
    ready: bool
    detail: str


DependencyChecker = Callable[[], DependencyCheck]


class ReadinessService:
    def __init__(self, checkers: Sequence[DependencyChecker]) -> None:
        self._checkers = tuple(checkers)

    def check(self) -> tuple[DependencyCheck, ...]:
        results: list[DependencyCheck] = []
        for checker in self._checkers:
            try:
                results.append(checker())
            except Exception:
                results.append(
                    DependencyCheck(
                        name=getattr(checker, "name", "unknown"),
                        ready=False,
                        detail="check failed; inspect the service logs",
                    )
                )
        return tuple(results)


class PostgresChecker:
    name = "postgres"

    def __init__(self, database_url: str, timeout_seconds: float) -> None:
        self._database_url = database_url
        self._timeout_seconds = timeout_seconds

    def __call__(self) -> DependencyCheck:
        import psycopg

        try:
            with psycopg.connect(
                self._database_url,
                connect_timeout=max(1, int(self._timeout_seconds)),
            ) as connection:
                value = connection.execute("SELECT 1").fetchone()
            if value != (1,):
                raise RuntimeError("unexpected readiness response")
        except Exception:
            return DependencyCheck(
                name=self.name,
                ready=False,
                detail="unavailable; check the PostgreSQL service",
            )
        return DependencyCheck(self.name, True, "accepting queries")


class Neo4jChecker:
    name = "neo4j"

    def __init__(
        self,
        uri: str,
        user: str,
        password: str,
        timeout_seconds: float,
    ) -> None:
        self._uri = uri
        self._auth = (user, password)
        self._timeout_seconds = timeout_seconds

    def __call__(self) -> DependencyCheck:
        from neo4j import GraphDatabase

        try:
            with (
                GraphDatabase.driver(
                    self._uri,
                    auth=self._auth,
                    connection_timeout=self._timeout_seconds,
                ) as driver,
                driver.session() as session,
            ):
                record = session.run("RETURN 1 AS ready").single(strict=True)
                if record["ready"] != 1:
                    raise RuntimeError("unexpected readiness response")
        except Exception:
            return DependencyCheck(
                name=self.name,
                ready=False,
                detail="unavailable; check the Neo4j service",
            )
        return DependencyCheck(self.name, True, "accepting queries")


class DocumentStorageChecker:
    name = "document_storage"

    def __init__(self, storage_path: str) -> None:
        self._storage_path = Path(storage_path)

    def __call__(self) -> DependencyCheck:
        try:
            self._storage_path.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=self._storage_path, prefix=".readiness-", delete=True):
                pass
        except OSError:
            return DependencyCheck(
                name=self.name,
                ready=False,
                detail="not writable; check the document-storage volume",
            )
        return DependencyCheck(self.name, True, "writable")


def build_readiness_service(
    settings: RuntimeSettings | None = None,
) -> ReadinessService:
    runtime = settings or RuntimeSettings.from_environment()
    return ReadinessService(
        checkers=[
            PostgresChecker(runtime.database_url, runtime.dependency_timeout_seconds),
            Neo4jChecker(
                runtime.neo4j_uri,
                runtime.neo4j_user,
                runtime.neo4j_password,
                runtime.dependency_timeout_seconds,
            ),
            DocumentStorageChecker(runtime.document_storage_path),
        ]
    )
