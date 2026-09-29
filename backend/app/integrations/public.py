"""Public interface of the replaceable provider adapters, for domain modules."""

from app.integrations.github import GitHubRepositoryProvider, parse_repository_url
from app.integrations.malware import (
    EICAR,
    ClamdScanner,
    FakeScanner,
    MalwareScanner,
    ScannerUnavailable,
    ScanVerdict,
)
from app.integrations.repositories import (
    RepositoryMetadata,
    RepositoryProvider,
    RepositoryProviderError,
)

__all__ = [
    "EICAR",
    "ClamdScanner",
    "FakeScanner",
    "GitHubRepositoryProvider",
    "MalwareScanner",
    "RepositoryMetadata",
    "RepositoryProvider",
    "RepositoryProviderError",
    "ScanVerdict",
    "ScannerUnavailable",
    "parse_repository_url",
]
