"""Public repository-provider interface for domain modules."""

from app.integrations.github import GitHubRepositoryProvider, parse_repository_url
from app.integrations.repositories import (
    RepositoryMetadata,
    RepositoryProvider,
    RepositoryProviderError,
)

__all__ = [
    "GitHubRepositoryProvider",
    "RepositoryMetadata",
    "RepositoryProvider",
    "RepositoryProviderError",
    "parse_repository_url",
]
