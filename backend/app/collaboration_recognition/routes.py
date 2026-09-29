"""HTTP boundary for optional repository links and synchronization."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine

from app.collaboration_recognition.repositories import (
    CachedMetadata,
    RepositoryLink,
    RepositoryRuleError,
    SyncHealth,
    create_repository_link,
    record_sync_failure,
    record_sync_success,
    remove_repository_link,
    repository_link_by_id,
    repository_link_for_output,
)
from app.identity.public import Principal, database_engine, require_principal, utc_now
from app.integrations.public import RepositoryProvider, RepositoryProviderError
from app.system.problems import ApplicationProblem

router = APIRouter()

EngineDependency = Annotated[Engine, Depends(database_engine)]
Viewer = Annotated[Principal, Depends(require_principal)]
IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=8, max_length=100, pattern=r"^[!-~]+$")
]
_RULE_STATUS = {"not_found": 404, "forbidden": 403, "conflict": 409, "invalid": 422}


class RepositoryLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repository_url: str = Field(min_length=1, max_length=500)


class RepositoryMetadataView(BaseModel):
    repository_id: str
    url: str
    owner: str
    name: str
    description: str | None
    default_branch: str
    primary_language: str | None
    license_spdx: str | None
    visibility: Literal["public", "private"]
    archived: bool
    provider_updated_at: datetime


class SyncHealthView(BaseModel):
    status: Literal[
        "never_synced",
        "healthy",
        "unavailable",
        "authentication_failed",
        "rate_limited",
        "not_found",
    ]
    provider: str | None
    adapter_version: str | None
    last_attempt_at: datetime | None
    last_success_at: datetime | None
    last_error_code: str | None
    retry_at: datetime | None


class RepositoryLinkView(BaseModel):
    id: UUID
    research_output_id: UUID
    provider: Literal["github"]
    repository_url: str
    repository_owner: str
    repository_name: str
    linked_at: datetime
    can_manage: bool
    sync: SyncHealthView
    metadata: RepositoryMetadataView | None


class OutputRepositoryLinkView(BaseModel):
    research_output_id: UUID
    can_manage: bool
    link: RepositoryLinkView | None


def repository_provider(request: Request) -> RepositoryProvider:
    provider: RepositoryProvider = request.app.state.repository_provider
    return provider


ProviderDependency = Annotated[RepositoryProvider, Depends(repository_provider)]


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except RepositoryRuleError as error:
        raise ApplicationProblem(
            _RULE_STATUS[error.kind], error.code, error.message, error.details
        ) from error


def _metadata(value: CachedMetadata | None) -> RepositoryMetadataView | None:
    if value is None:
        return None
    return RepositoryMetadataView(
        repository_id=value.repository_id,
        url=value.url,
        owner=value.owner,
        name=value.name,
        description=value.description,
        default_branch=value.default_branch,
        primary_language=value.primary_language,
        license_spdx=value.license_spdx,
        visibility=value.visibility,
        archived=value.archived,
        provider_updated_at=value.provider_updated_at,
    )


def _health(value: SyncHealth) -> SyncHealthView:
    return SyncHealthView(
        status=value.status,
        provider=value.provider,
        adapter_version=value.adapter_version,
        last_attempt_at=value.last_attempt_at,
        last_success_at=value.last_success_at,
        last_error_code=value.last_error_code,
        retry_at=value.retry_at,
    )


def _view(value: RepositoryLink) -> RepositoryLinkView:
    return RepositoryLinkView(
        id=value.id,
        research_output_id=value.research_output_id,
        provider="github",
        repository_url=value.repository_url,
        repository_owner=value.repository_owner,
        repository_name=value.repository_name,
        linked_at=value.linked_at,
        can_manage=value.can_manage,
        sync=_health(value.sync),
        metadata=_metadata(value.metadata),
    )


@router.get(
    "/research-outputs/{output_id}/repository-link", response_model=OutputRepositoryLinkView
)
def output_repository_link_route(
    output_id: UUID, principal: Viewer, engine: EngineDependency
) -> OutputRepositoryLinkView:
    with _transaction(engine, write=False) as connection:
        target, link = repository_link_for_output(connection, principal, output_id, now=utc_now())
        return OutputRepositoryLinkView(
            research_output_id=target.id,
            can_manage=target.can_manage_repository,
            link=None if link is None else _view(link),
        )


@router.post(
    "/research-outputs/{output_id}/repositories",
    response_model=RepositoryLinkView,
    status_code=status.HTTP_201_CREATED,
)
def create_repository_link_route(
    output_id: UUID,
    body: RepositoryLinkRequest,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> RepositoryLinkView:
    with _transaction(engine, write=True) as connection:
        link, created = create_repository_link(
            connection,
            principal,
            output_id,
            repository_url=body.repository_url,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        view = _view(link)
    if not created:
        response.status_code = status.HTTP_200_OK
    return view


@router.delete("/repository-links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_repository_link_route(
    link_id: UUID, principal: Viewer, engine: EngineDependency
) -> Response:
    with _transaction(engine, write=True) as connection:
        remove_repository_link(connection, principal, link_id, now=utc_now())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/repository-links/{link_id}/sync", response_model=RepositoryLinkView)
def sync_repository_link_route(
    link_id: UUID,
    principal: Viewer,
    engine: EngineDependency,
    provider: ProviderDependency,
) -> RepositoryLinkView:
    with _transaction(engine, write=False) as connection:
        link = repository_link_by_id(
            connection, principal, link_id, now=utc_now(), require_manage=True
        )
    try:
        metadata = provider.fetch(link.repository_owner, link.repository_name)
    except RepositoryProviderError as error:
        with _transaction(engine, write=True) as connection:
            failed = record_sync_failure(
                connection,
                principal,
                link_id,
                error,
                provider=provider.provider,
                adapter_version=provider.adapter_version,
                now=utc_now(),
            )
            return _view(failed)
    with _transaction(engine, write=True) as connection:
        synced = record_sync_success(
            connection,
            principal,
            link_id,
            metadata,
            provider=provider.provider,
            adapter_version=provider.adapter_version,
            now=utc_now(),
        )
        return _view(synced)


@router.get("/repository-links/{link_id}/sync-status", response_model=SyncHealthView)
def repository_sync_status_route(
    link_id: UUID, principal: Viewer, engine: EngineDependency
) -> SyncHealthView:
    with _transaction(engine, write=False) as connection:
        link = repository_link_by_id(connection, principal, link_id, now=utc_now())
        return _health(link.sync)
