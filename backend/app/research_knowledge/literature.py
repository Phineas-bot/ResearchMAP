"""Published literature for a proposal, from OpenAlex (RM-115, ADR-019, policy §4.3).

The proposal's owner asks; the revision's title and keywords, and nothing else, go to the
configured provider in a background job. Results are external, attributed and advisory:
nothing here changes a proposal, a ResearchWork or a decision. Only the owner reads them.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, func, select, update

from app.governance_audit.public import record_audit
from app.identity.public import Principal
from app.integrations.public import (
    MAX_QUERY_LENGTH,
    SEARCH_LIMIT,
    ScholarlyLiteratureProvider,
    ScholarlyProviderError,
)
from app.research_knowledge.tables import literature_search_results, literature_searches
from app.research_lifecycle.public import proposal_access, revision_access, revision_texts
from app.system.observability import current_correlation_id
from app.system.work import background_jobs, enqueue_job

LOGGER = logging.getLogger(__name__)

RUN_LITERATURE_JOB = "research_knowledge.run_literature_search"
# The same query on the same revision within this window shows the stored result.
REUSE_WINDOW = timedelta(days=7)

SearchStatus = Literal["queued", "running", "completed", "failed"]

searches = literature_searches
results = literature_search_results


class LiteratureRuleError(Exception):
    def __init__(
        self, kind: Literal["not_found", "invalid", "unavailable"], code: str, message: str
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.code = code
        self.message = message


def _not_found() -> LiteratureRuleError:
    return LiteratureRuleError("not_found", "not_found", "Resource not found.")


def _correlation_id() -> UUID:
    current = current_correlation_id()
    try:
        return UUID(current) if current else uuid4()
    except ValueError:
        return uuid4()


@dataclass(frozen=True, slots=True)
class Query:
    """Exactly what is sent, stored and audited: never more than the provider receives."""

    title: str
    keywords: tuple[str, ...]
    text: str


def build_query(title: str, keywords: tuple[str, ...]) -> Query:
    """The title, then as many whole keywords as fit. Nothing else (policy §4.3)."""
    kept_title = " ".join(title.split())[:MAX_QUERY_LENGTH].strip()
    text = kept_title
    kept: list[str] = []
    for keyword in (" ".join(keyword.split()) for keyword in keywords):
        if not keyword:
            continue
        candidate = f"{text} {keyword}"
        if len(candidate) > MAX_QUERY_LENGTH:
            break
        kept.append(keyword)
        text = candidate
    return Query(title=kept_title, keywords=tuple(kept), text=text)


def _owner_revision(connection: Connection, principal: Principal, version_id: UUID) -> Any:
    access = revision_access(connection, principal, version_id)
    # Owner only (owner decision): anyone else gets the same answer as a missing revision.
    if access is None or access.proposal.scope.kind != "owner":
        raise _not_found()
    return access


def request_search(
    connection: Connection,
    principal: Principal,
    version_id: UUID,
    *,
    provider: ScholarlyLiteratureProvider | None,
    now: datetime,
) -> tuple[UUID, UUID, bool]:
    """Queue a search of this revision, or reuse a pending or recent one.

    Returns the search, its proposal and whether it was newly queued.
    """
    access = _owner_revision(connection, principal, version_id)
    if provider is None:
        raise LiteratureRuleError(
            "unavailable",
            "literature_search_disabled",
            "Published literature search is turned off on this site.",
        )
    text = revision_texts(connection, [version_id])[version_id]
    if not text.title.strip():
        raise LiteratureRuleError(
            "invalid", "literature_needs_title", "Add a title before searching for literature."
        )
    query = build_query(text.title, text.keywords)
    sent = query.text
    lock_key = f"{RUN_LITERATURE_JOB}:{version_id}"
    connection.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(lock_key, 0))))
    reusable = connection.execute(
        select(searches.c.id)
        .where(
            searches.c.proposal_version_id == version_id,
            searches.c.query_text == sent,
            searches.c.provider == provider.provider,
            searches.c.status.in_(("queued", "completed")),
            searches.c.requested_at >= now - REUSE_WINDOW,
        )
        .order_by(searches.c.requested_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if reusable is not None:
        return reusable, access.proposal.proposal_id, False
    search_id = uuid4()
    job_id = enqueue_job(
        connection,
        kind=RUN_LITERATURE_JOB,
        payload={"search_id": str(search_id)},
        idempotency_key=f"{RUN_LITERATURE_JOB}:{search_id}",
        correlation_id=_correlation_id(),
        now=now,
    )
    assert job_id is not None, "a new search always has a new job"
    connection.execute(
        searches.insert().values(
            id=search_id,
            proposal_id=access.proposal.proposal_id,
            proposal_version_id=version_id,
            requested_by=principal.user_id,
            requested_at=now,
            job_id=job_id,
            provider=provider.provider,
            adapter_version=provider.adapter_version,
            query_title=query.title,
            query_keywords=list(query.keywords),
            query_text=sent,
            status="queued",
        )
    )
    record_audit(
        connection,
        action="literature.search_requested",
        resource_type="proposal",
        resource_id=access.proposal.proposal_id,
        actor_user_id=principal.user_id,
        actor_role=None if principal.active_role is None else principal.active_role.role_code,
        occurred_at=now,
        details={
            "search_id": str(search_id),
            "version_number": access.version_number,
            "provider": provider.provider,
            "adapter_version": provider.adapter_version,
            "query": sent,
        },
    )
    LOGGER.info("literature search queued", extra={"search_id": str(search_id)})
    return search_id, access.proposal.proposal_id, True


def run_search(
    connection: Connection,
    search_id: UUID,
    provider: ScholarlyLiteratureProvider | None,
    *,
    now: datetime,
) -> None:
    """Ask the provider once. A provider failure is recorded on the search, not retried."""
    row = (
        connection.execute(select(searches).where(searches.c.id == search_id).with_for_update())
        .mappings()
        .first()
    )
    if row is None or row["status"] != "queued":
        return
    if provider is None:
        failure: str | None = "unavailable"
        found = None
    else:
        try:
            found = provider.search(row["query_text"], limit=SEARCH_LIMIT)
            failure = None
        except ScholarlyProviderError as error:
            found = None
            failure = error.kind
        except Exception:
            # An adapter defect must not leave the search queued and retrying: record it.
            LOGGER.exception("literature provider raised", extra={"search_id": str(search_id)})
            found = None
            failure = "unavailable"
    if found is None:
        connection.execute(
            update(searches)
            .where(searches.c.id == search_id)
            .values(status="failed", failure_kind=failure, completed_at=now)
        )
        LOGGER.warning(
            "literature search failed", extra={"search_id": str(search_id), "kind": failure}
        )
        return
    if found.works:
        connection.execute(
            results.insert(),
            [
                {
                    "search_id": search_id,
                    "rank": rank,
                    "provider_work_id": work.provider_work_id,
                    "doi": work.doi,
                    "title": work.title,
                    "authors": list(work.authors),
                    "author_count": work.author_count,
                    "publication_year": work.year,
                    "venue": work.venue,
                    "cited_by_count": work.cited_by_count,
                    "open_access_url": work.open_access_url,
                    "landing_url": work.landing_url,
                }
                for rank, work in enumerate(found.works, start=1)
            ],
        )
    connection.execute(
        update(searches)
        .where(searches.c.id == search_id)
        .values(status="completed", total_results=found.total, completed_at=now)
    )


# Reading ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Work:
    rank: int
    title: str
    authors: tuple[str, ...]
    author_count: int
    year: int | None
    venue: str | None
    cited_by_count: int
    doi: str | None
    landing_url: str
    open_access_url: str | None
    provider_work_id: str


@dataclass(frozen=True, slots=True)
class Search:
    id: UUID
    version_id: UUID
    version_number: int
    status: SearchStatus
    failure_kind: str | None
    provider: str
    adapter_version: str
    query_title: str
    query_keywords: tuple[str, ...]
    query_text: str
    requested_at: datetime
    completed_at: datetime | None
    total_results: int | None
    works: tuple[Work, ...]


@dataclass(frozen=True, slots=True)
class LiteratureView:
    """The owner's latest search of the proposal, and the revision they work from."""

    reference_version_number: int
    search: Search | None


def _status(row: Any) -> SearchStatus:
    if row["status"] == "queued" and row["job_status"] == "running":
        return "running"
    return row["status"]


def latest_search(
    connection: Connection, principal: Principal, proposal_id: UUID
) -> LiteratureView:
    access = proposal_access(connection, principal, [proposal_id]).get(proposal_id)
    if access is None or access.scope.kind != "owner":
        raise _not_found()
    row = (
        connection.execute(
            select(searches, background_jobs.c.status.label("job_status"))
            .join(background_jobs, background_jobs.c.id == searches.c.job_id)
            .where(searches.c.proposal_id == proposal_id)
            .order_by(searches.c.requested_at.desc(), searches.c.id.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    if row is None:
        return LiteratureView(access.reference_version_number, None)
    version = revision_texts(connection, [row["proposal_version_id"]])[row["proposal_version_id"]]
    works = tuple(
        Work(
            rank=item["rank"],
            title=item["title"],
            authors=tuple(item["authors"]),
            author_count=item["author_count"],
            year=item["publication_year"],
            venue=item["venue"],
            cited_by_count=item["cited_by_count"],
            doi=item["doi"],
            landing_url=item["landing_url"],
            open_access_url=item["open_access_url"],
            provider_work_id=item["provider_work_id"],
        )
        for item in connection.execute(
            select(results).where(results.c.search_id == row["id"]).order_by(results.c.rank)
        ).mappings()
    )
    return LiteratureView(
        access.reference_version_number,
        Search(
            id=row["id"],
            version_id=row["proposal_version_id"],
            version_number=version.version_number,
            status=_status(row),
            failure_kind=row["failure_kind"],
            provider=row["provider"],
            adapter_version=row["adapter_version"],
            query_title=row["query_title"],
            query_keywords=tuple(row["query_keywords"]),
            query_text=row["query_text"],
            requested_at=row["requested_at"],
            completed_at=row["completed_at"],
            total_results=row["total_results"],
            works=works,
        ),
    )
