"""Owner-controlled repository links and resilient cached metadata."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, delete, select, update
from sqlalchemy.exc import IntegrityError

from app.collaboration_recognition.tables import repository_links, repository_metadata
from app.documents_submissions.public import RepositoryOutputTarget, repository_output_target
from app.governance_audit.public import record_audit
from app.identity.public import Principal
from app.integrations.public import (
    RepositoryMetadata,
    RepositoryProviderError,
    parse_repository_url,
)
from app.system.observability import current_correlation_id
from app.system.work import OutboxMessage, append_outbox_event

RuleKind = Literal["not_found", "forbidden", "conflict", "invalid"]
SyncStatus = Literal[
    "never_synced",
    "healthy",
    "unavailable",
    "authentication_failed",
    "rate_limited",
    "not_found",
]

SAFE_ERROR_CODES = {
    "authentication_failed": "provider_authentication_failed",
    "not_found": "repository_not_found",
    "rate_limited": "provider_rate_limited",
    "unavailable": "provider_unavailable",
}


class RepositoryRuleError(Exception):
    def __init__(
        self,
        kind: RuleKind,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass(frozen=True, slots=True)
class CachedMetadata:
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


@dataclass(frozen=True, slots=True)
class SyncHealth:
    status: SyncStatus
    provider: str | None
    adapter_version: str | None
    last_attempt_at: datetime | None
    last_success_at: datetime | None
    last_error_code: str | None
    retry_at: datetime | None


@dataclass(frozen=True, slots=True)
class RepositoryLink:
    id: UUID
    research_output_id: UUID
    provider: str
    repository_owner: str
    repository_name: str
    repository_url: str
    linked_at: datetime
    can_manage: bool
    sync: SyncHealth
    metadata: CachedMetadata | None


def _not_found() -> RepositoryRuleError:
    return RepositoryRuleError("not_found", "not_found", "Resource not found.")


def _actor_role(principal: Principal) -> str | None:
    return None if principal.active_role is None else principal.active_role.role_code


def _correlation_id() -> UUID:
    value = current_correlation_id()
    return UUID(value) if value is not None else uuid4()


def _target(
    connection: Connection, principal: Principal, output_id: UUID, *, now: datetime
) -> RepositoryOutputTarget:
    target = repository_output_target(connection, principal, output_id, now=now)
    if target is None:
        raise _not_found()
    return target


def _can_manage(target: RepositoryOutputTarget) -> None:
    if not target.can_manage_repository:
        raise RepositoryRuleError(
            "forbidden",
            "repository_link_not_permitted",
            "Only the research owner, acting as a researcher, can manage this repository link.",
        )


def _select_link() -> Any:
    return select(
        repository_links.c.id,
        repository_links.c.research_output_id,
        repository_links.c.provider,
        repository_links.c.repository_owner,
        repository_links.c.repository_name,
        repository_links.c.repository_url,
        repository_links.c.linked_at,
        repository_metadata.c.provider_repository_id,
        repository_metadata.c.canonical_url,
        repository_metadata.c.repository_owner.label("metadata_owner"),
        repository_metadata.c.repository_name.label("metadata_name"),
        repository_metadata.c.description,
        repository_metadata.c.default_branch,
        repository_metadata.c.primary_language,
        repository_metadata.c.license_spdx,
        repository_metadata.c.visibility,
        repository_metadata.c.archived,
        repository_metadata.c.provider_updated_at,
        repository_metadata.c.sync_status,
        repository_metadata.c.provider.label("metadata_provider"),
        repository_metadata.c.adapter_version,
        repository_metadata.c.last_attempt_at,
        repository_metadata.c.last_success_at,
        repository_metadata.c.last_error_code,
        repository_metadata.c.retry_at,
    ).join(
        repository_metadata,
        repository_metadata.c.repository_link_id == repository_links.c.id,
    )


def _link(row: RowMapping, *, can_manage: bool) -> RepositoryLink:
    cached = None
    if row["provider_repository_id"] is not None:
        cached = CachedMetadata(
            repository_id=row["provider_repository_id"],
            url=row["canonical_url"],
            owner=row["metadata_owner"],
            name=row["metadata_name"],
            description=row["description"],
            default_branch=row["default_branch"],
            primary_language=row["primary_language"],
            license_spdx=row["license_spdx"],
            visibility=row["visibility"],
            archived=row["archived"],
            provider_updated_at=row["provider_updated_at"],
        )
    return RepositoryLink(
        id=row["id"],
        research_output_id=row["research_output_id"],
        provider=row["provider"],
        repository_owner=row["repository_owner"],
        repository_name=row["repository_name"],
        repository_url=row["repository_url"],
        linked_at=row["linked_at"],
        can_manage=can_manage,
        sync=SyncHealth(
            status=row["sync_status"],
            provider=row["metadata_provider"],
            adapter_version=row["adapter_version"],
            last_attempt_at=row["last_attempt_at"],
            last_success_at=row["last_success_at"],
            last_error_code=row["last_error_code"],
            retry_at=row["retry_at"],
        ),
        metadata=cached,
    )


def repository_link_for_output(
    connection: Connection, principal: Principal, output_id: UUID, *, now: datetime
) -> tuple[RepositoryOutputTarget, RepositoryLink | None]:
    target = _target(connection, principal, output_id, now=now)
    row = (
        connection.execute(_select_link().where(repository_links.c.research_output_id == output_id))
        .mappings()
        .first()
    )
    return target, None if row is None else _link(row, can_manage=target.can_manage_repository)


def repository_link_by_id(
    connection: Connection,
    principal: Principal,
    link_id: UUID,
    *,
    now: datetime,
    require_manage: bool = False,
) -> RepositoryLink:
    row = (
        connection.execute(_select_link().where(repository_links.c.id == link_id))
        .mappings()
        .first()
    )
    if row is None:
        raise _not_found()
    target = _target(connection, principal, row["research_output_id"], now=now)
    if require_manage:
        _can_manage(target)
    return _link(row, can_manage=target.can_manage_repository)


def create_repository_link(
    connection: Connection,
    principal: Principal,
    output_id: UUID,
    *,
    repository_url: str,
    idempotency_key: str,
    now: datetime,
) -> tuple[RepositoryLink, bool]:
    target = _target(connection, principal, output_id, now=now)
    _can_manage(target)
    if target.output_type != "SOFTWARE":
        raise RepositoryRuleError(
            "conflict",
            "repository_output_ineligible",
            "Only a software output can have a repository link.",
        )
    try:
        reference = parse_repository_url(repository_url)
    except ValueError as error:
        raise RepositoryRuleError(
            "invalid",
            "repository_url_invalid",
            "Check the repository URL before linking it.",
            {"field_errors": [{"field": "repository_url", "message": str(error)}]},
        ) from error
    retry = (
        connection.execute(
            select(repository_links).where(
                repository_links.c.linked_by == principal.user_id,
                repository_links.c.idempotency_key == idempotency_key,
            )
        )
        .mappings()
        .first()
    )
    if retry is not None:
        if (
            retry["research_output_id"] == output_id
            and retry["repository_owner"] == reference.owner
            and retry["repository_name"] == reference.name
        ):
            return repository_link_by_id(connection, principal, retry["id"], now=now), False
        raise RepositoryRuleError(
            "conflict",
            "idempotency_key_reused",
            "This idempotency key was already used for a different request.",
        )
    existing = connection.execute(
        select(repository_links.c.id).where(repository_links.c.research_output_id == output_id)
    ).scalar_one_or_none()
    if existing is not None:
        raise RepositoryRuleError(
            "conflict",
            "repository_already_linked",
            "This software output already has a repository link.",
        )
    link_id = uuid4()
    try:
        with connection.begin_nested():
            connection.execute(
                repository_links.insert().values(
                    id=link_id,
                    research_output_id=output_id,
                    provider="github",
                    repository_owner=reference.owner,
                    repository_name=reference.name,
                    repository_url=reference.url,
                    linked_by=principal.user_id,
                    idempotency_key=idempotency_key,
                    linked_at=now,
                    updated_at=now,
                )
            )
            connection.execute(
                repository_metadata.insert().values(
                    repository_link_id=link_id,
                    sync_status="never_synced",
                )
            )
    except IntegrityError as error:
        raise RepositoryRuleError(
            "conflict",
            "repository_already_linked",
            "This software output already has a repository link.",
        ) from error
    record_audit(
        connection,
        action="repository_link.created",
        resource_type="repository_link",
        resource_id=link_id,
        actor_user_id=principal.user_id,
        actor_role=_actor_role(principal),
        occurred_at=now,
        details={"research_output_id": str(output_id), "provider": "github"},
    )
    return repository_link_by_id(connection, principal, link_id, now=now), True


def remove_repository_link(
    connection: Connection, principal: Principal, link_id: UUID, *, now: datetime
) -> None:
    link = repository_link_by_id(connection, principal, link_id, now=now, require_manage=True)
    record_audit(
        connection,
        action="repository_link.removed",
        resource_type="repository_link",
        resource_id=link.id,
        actor_user_id=principal.user_id,
        actor_role=_actor_role(principal),
        occurred_at=now,
        details={"research_output_id": str(link.research_output_id), "provider": link.provider},
    )
    connection.execute(delete(repository_links).where(repository_links.c.id == link.id))


def record_sync_success(
    connection: Connection,
    principal: Principal,
    link_id: UUID,
    metadata: RepositoryMetadata,
    *,
    provider: str,
    adapter_version: str,
    now: datetime,
) -> RepositoryLink:
    link = repository_link_by_id(connection, principal, link_id, now=now, require_manage=True)
    connection.execute(
        update(repository_links)
        .where(repository_links.c.id == link.id)
        .values(
            repository_owner=metadata.owner,
            repository_name=metadata.name,
            repository_url=metadata.canonical_url,
            updated_at=now,
        )
    )
    connection.execute(
        update(repository_metadata)
        .where(repository_metadata.c.repository_link_id == link.id)
        .values(
            provider_repository_id=metadata.provider_repository_id,
            canonical_url=metadata.canonical_url,
            repository_owner=metadata.owner,
            repository_name=metadata.name,
            description=metadata.description,
            default_branch=metadata.default_branch,
            primary_language=metadata.primary_language,
            license_spdx=metadata.license_spdx,
            visibility=metadata.visibility,
            archived=metadata.archived,
            provider_updated_at=metadata.provider_updated_at,
            sync_status="healthy",
            provider=provider,
            adapter_version=adapter_version,
            last_attempt_at=now,
            last_success_at=now,
            last_error_code=None,
            retry_at=None,
        )
    )
    record_audit(
        connection,
        action="repository_link.synced",
        resource_type="repository_link",
        resource_id=link.id,
        actor_user_id=principal.user_id,
        actor_role=_actor_role(principal),
        occurred_at=now,
        details={"provider": provider, "adapter_version": adapter_version},
    )
    return repository_link_by_id(connection, principal, link.id, now=now)


def record_sync_failure(
    connection: Connection,
    principal: Principal,
    link_id: UUID,
    error: RepositoryProviderError,
    *,
    provider: str,
    adapter_version: str,
    now: datetime,
) -> RepositoryLink:
    link = repository_link_by_id(connection, principal, link_id, now=now, require_manage=True)
    safe_code = SAFE_ERROR_CODES[error.kind]
    connection.execute(
        update(repository_metadata)
        .where(repository_metadata.c.repository_link_id == link.id)
        .values(
            sync_status=error.kind,
            provider=provider,
            adapter_version=adapter_version,
            last_attempt_at=now,
            last_error_code=safe_code,
            retry_at=error.retry_at,
        )
    )
    append_outbox_event(
        connection,
        OutboxMessage(
            event_type="collaboration_recognition.repository_sync_failed",
            aggregate_type="repository_link",
            aggregate_id=link.id,
            actor=_actor_role(principal) or "authenticated_user",
            correlation_id=_correlation_id(),
            payload={
                "repository_link_id": str(link.id),
                "research_output_id": str(link.research_output_id),
                "provider": provider,
                "status": error.kind,
            },
        ),
        now=now,
    )
    record_audit(
        connection,
        action="repository_link.sync_failed",
        resource_type="repository_link",
        resource_id=link.id,
        actor_user_id=principal.user_id,
        actor_role=_actor_role(principal),
        occurred_at=now,
        details={"provider": provider, "status": error.kind, "error_code": safe_code},
    )
    return repository_link_by_id(connection, principal, link.id, now=now)
