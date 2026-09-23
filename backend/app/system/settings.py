import os
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RuntimeSettings:
    database_url: str
    neo4j_uri: str
    neo4j_user: str
    neo4j_password: str
    document_storage_path: str
    dependency_timeout_seconds: float

    @classmethod
    def from_environment(cls) -> "RuntimeSettings":
        return cls(
            database_url=os.getenv(
                "DATABASE_URL",
                "postgresql://researchmap:researchmap-local-only@postgres:5432/researchmap",
            ),
            neo4j_uri=os.getenv("NEO4J_URI", "bolt://neo4j:7687"),
            neo4j_user=os.getenv("NEO4J_USER", "neo4j"),
            neo4j_password=os.getenv("NEO4J_PASSWORD", "researchmap-local-only"),
            document_storage_path=os.getenv(
                "DOCUMENT_STORAGE_PATH", "/var/lib/researchmap/documents"
            ),
            dependency_timeout_seconds=float(os.getenv("DEPENDENCY_TIMEOUT_SECONDS", "2")),
        )
