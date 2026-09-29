"""Public interface of the replaceable provider adapters, for domain modules."""

from app.integrations.documents import (
    DocumentParser,
    DocumentParserFailure,
    ExtractedDocument,
    ExtractedPage,
)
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
    "DocumentParser",
    "DocumentParserFailure",
    "FakeScanner",
    "ExtractedDocument",
    "ExtractedPage",
    "GitHubRepositoryProvider",
    "MalwareScanner",
    "RepositoryMetadata",
    "RepositoryProvider",
    "RepositoryProviderError",
    "ScanVerdict",
    "ScannerUnavailable",
    "parse_repository_url",
]
