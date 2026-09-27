"""Related-work checks: requested, run and read inside the scope that owns them.

A check compares one exact proposal revision with the revisions its scope can
already open (``research_lifecycle.public.comparison_corpus``). The corpus is
fixed before any vector is compared, so nothing outside it can affect a score,
a result, a count or an excerpt. Reading a report checks every match against the
reader's access again.

Checks are advisory evidence. Nothing here changes a proposal or records a decision.
"""

import hashlib
import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, Float, RowMapping, Select, and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.identity.public import Principal, display_names
from app.intelligence.embeddings import Embedder
from app.intelligence.model import ModelSpec
from app.organization.public import get_department
from app.research_knowledge import evidence
from app.research_knowledge.tables import (
    knowledge_index_versions,
    proposal_overlap_analyses,
    proposal_overlap_matches,
    proposal_text_embeddings,
)
from app.research_lifecycle.public import (
    CheckScope,
    ProposalAccess,
    RevisionText,
    comparison_corpus,
    proposal_access,
    revision_access,
    revision_references,
    revision_texts,
)
from app.system.observability import current_correlation_id
from app.system.work import (
    NonRetryableJobError,
    OutboxEvent,
    background_jobs,
    enqueue_job,
    utc_now,
)

LOGGER = logging.getLogger(__name__)

RUN_CHECK_JOB = "research_knowledge.run_overlap_analysis"
EXCERPT_LENGTH = 240
CORPUS_DEFINITIONS = {"owner": "owner-proposals-v1", "department": "department-submitted-v1"}

CheckState = Literal["queued", "running", "completed", "failed"]
Field = Literal["topic", "method"]

analyses = proposal_overlap_analyses
matches = proposal_overlap_matches


class CheckRuleError(Exception):
    def __init__(self, kind: Literal["not_found", "invalid"], code: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.code = code
        self.message = message


def _not_found() -> CheckRuleError:
    return CheckRuleError("not_found", "not_found", "Resource not found.")


def _correlation_id() -> UUID:
    current = current_correlation_id()
    return UUID(current) if current is not None else uuid4()


def _text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _in_scope(scope: CheckScope) -> Any:
    owner = (
        analyses.c.scope_owner_id == scope.owner_user_id
        if scope.owner_user_id is not None
        else analyses.c.scope_owner_id.is_(None)
    )
    return and_(
        analyses.c.scope == scope.kind,
        analyses.c.scope_department_id == scope.department_id,
        owner,
    )


# Requesting ------------------------------------------------------------------


def request_check(
    connection: Connection, principal: Principal, version_id: UUID, *, now: datetime
) -> tuple[UUID, bool]:
    """Queue a check of a revision in the caller's scope; reuse one still pending.

    Returns the check and whether it was newly queued.
    """
    access = revision_access(connection, principal, version_id)
    if access is None:
        raise _not_found()
    target = revision_texts(connection, [version_id])[version_id]
    if not target.title.strip() or not target.abstract.strip():
        raise CheckRuleError(
            "invalid",
            "analysis_needs_content",
            "Add a title and an abstract before running a related-work check.",
        )
    scope = access.proposal.scope
    # One pending check per revision and scope, even for simultaneous requests.
    lock_key = f"{RUN_CHECK_JOB}:{version_id}:{scope.kind}:{scope.owner_user_id}"
    connection.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(lock_key, 0))))
    pending = connection.execute(
        select(analyses.c.id)
        .join(background_jobs, background_jobs.c.id == analyses.c.job_id)
        .where(
            analyses.c.proposal_version_id == version_id,
            _in_scope(scope),
            analyses.c.completed_at.is_(None),
            background_jobs.c.status.in_(("queued", "running")),
        )
        .order_by(analyses.c.requested_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if pending is not None:
        return pending, False
    analysis_id = uuid4()
    job_id = enqueue_job(
        connection,
        kind=RUN_CHECK_JOB,
        payload={"analysis_id": str(analysis_id)},
        idempotency_key=f"{RUN_CHECK_JOB}:{analysis_id}",
        correlation_id=_correlation_id(),
        now=now,
    )
    assert job_id is not None, "a new check always has a new job"
    connection.execute(
        analyses.insert().values(
            id=analysis_id,
            proposal_id=access.proposal.proposal_id,
            proposal_version_id=version_id,
            scope=scope.kind,
            scope_department_id=scope.department_id,
            scope_owner_id=scope.owner_user_id,
            origin="request",
            requested_by=principal.user_id,
            requested_at=now,
            job_id=job_id,
        )
    )
    LOGGER.info(
        "related-work check queued",
        extra={"analysis_id": str(analysis_id), "job_id": str(job_id), "scope": scope.kind},
    )
    return analysis_id, True


def queue_submission_check(connection: Connection, event: OutboxEvent) -> None:
    """Queue the department check for a newly submitted revision, exactly once."""
    version_id = UUID(str(event.payload["version_id"]))
    analysis_id = uuid4()
    now = utc_now()
    job_id = enqueue_job(
        connection,
        kind=RUN_CHECK_JOB,
        payload={"analysis_id": str(analysis_id)},
        idempotency_key=f"{RUN_CHECK_JOB}:submission:{version_id}",
        correlation_id=event.correlation_id,
        now=now,
    )
    if job_id is None:
        return
    connection.execute(
        analyses.insert().values(
            id=analysis_id,
            proposal_id=UUID(str(event.payload["proposal_id"])),
            proposal_version_id=version_id,
            scope="department",
            scope_department_id=UUID(str(event.payload["department_id"])),
            scope_owner_id=None,
            origin="submission",
            requested_by=None,
            requested_at=now,
            job_id=job_id,
        )
    )
    LOGGER.info(
        "related-work check queued",
        extra={"analysis_id": str(analysis_id), "job_id": str(job_id), "scope": "department"},
    )


# Running ---------------------------------------------------------------------


def ensure_index_version(connection: Connection, spec: ModelSpec, *, now: datetime) -> UUID:
    identity = {
        "model_name": spec.name,
        "model_revision": spec.revision,
        "weights_sha256": spec.weights_sha256,
        "dimensions": spec.dimensions,
        "preprocessing_version": evidence.PREPROCESSING_VERSION,
    }
    connection.execute(
        postgres_insert(knowledge_index_versions)
        .values(id=uuid4(), created_at=now, **identity)
        .on_conflict_do_nothing(constraint="uq_knowledge_index_versions_identity")
    )
    return connection.execute(
        select(knowledge_index_versions.c.id).where(
            *(knowledge_index_versions.c[name] == value for name, value in identity.items())
        )
    ).scalar_one()


def _field_texts(text: RevisionText) -> dict[Field, str]:
    fields: dict[Field, str] = {
        "topic": evidence.topic_text(text.title, text.abstract),
        "method": evidence.method_text(text.methodology_summary),
    }
    return {field: value for field, value in fields.items() if value}


def embed_missing(
    connection: Connection,
    embedder: Embedder,
    index_version_id: UUID,
    texts: Mapping[tuple[UUID, Field], str],
    *,
    now: datetime,
) -> int:
    """Embed the texts this index version lacks. Stored vectors are reused, never redone."""
    if not texts:
        return 0
    stored = {
        (version_id, field): digest
        for version_id, field, digest in connection.execute(
            select(
                proposal_text_embeddings.c.proposal_version_id,
                proposal_text_embeddings.c.field,
                proposal_text_embeddings.c.text_sha256,
            ).where(
                proposal_text_embeddings.c.index_version_id == index_version_id,
                proposal_text_embeddings.c.proposal_version_id.in_(
                    list({version_id for version_id, _ in texts})
                ),
            )
        )
    }
    missing: list[tuple[tuple[UUID, Field], str]] = []
    for key, text in texts.items():
        digest = stored.get(key)
        if digest is None:
            missing.append((key, text))
        elif digest != _text_sha256(text):
            # Revisions never change, so a different text means preprocessing changed
            # without a new PREPROCESSING_VERSION.
            raise NonRetryableJobError("An index version would mix preprocessing versions.")
    if not missing:
        return 0
    vectors = embedder.embed([text for _, text in missing])
    connection.execute(
        postgres_insert(proposal_text_embeddings)
        .values(
            [
                {
                    "index_version_id": index_version_id,
                    "proposal_version_id": version_id,
                    "field": field,
                    "text_sha256": _text_sha256(text),
                    "embedding": vector,
                    "created_at": now,
                }
                for ((version_id, field), text), vector in zip(missing, vectors, strict=True)
            ]
        )
        .on_conflict_do_nothing()
    )
    return len(missing)


def _similarities(
    connection: Connection, index_version_id: UUID, target_id: UUID, corpus_ids: Sequence[UUID]
) -> dict[UUID, dict[str, float]]:
    """Similarity of each corpus revision to the target, per field, computed in pgvector.

    Only corpus revisions are compared, so nothing outside the scope is ever scored.
    """
    if not corpus_ids:
        return {}
    target = proposal_text_embeddings.alias("target")
    other = proposal_text_embeddings.alias("other")
    distance = other.c.embedding.op("<=>", return_type=Float())(target.c.embedding)
    rows = connection.execute(
        select(other.c.proposal_version_id, other.c.field, distance)
        .join(
            target,
            and_(
                target.c.index_version_id == other.c.index_version_id,
                target.c.field == other.c.field,
                target.c.proposal_version_id == target_id,
            ),
        )
        .where(
            other.c.index_version_id == index_version_id,
            other.c.proposal_version_id.in_(list(corpus_ids)),
        )
    )
    result: dict[UUID, dict[str, float]] = {}
    for version_id, field, cosine_distance in rows:
        result.setdefault(version_id, {})[field] = evidence.similarity(1.0 - float(cosine_distance))
    return result


def _corpus_snapshot(
    scope: CheckScope, target: RevisionText, corpus: Sequence[RevisionText]
) -> dict[str, Any]:
    def entry(text: RevisionText) -> dict[str, str | None]:
        fields = _field_texts(text)
        return {
            "version_id": str(text.version_id),
            "topic_sha256": _text_sha256(fields["topic"]) if "topic" in fields else None,
            "method_sha256": _text_sha256(fields["method"]) if "method" in fields else None,
        }

    revisions = [entry(text) for text in corpus]
    digest = hashlib.sha256(
        json.dumps(revisions, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "definition": CORPUS_DEFINITIONS[scope.kind],
        "size": len(revisions),
        "digest": digest,
        "checked": entry(target),
        "revisions": revisions,
    }


def run_check(
    connection: Connection,
    analysis_id: UUID,
    embedder: Embedder,
    *,
    now: Callable[[], datetime] = utc_now,
) -> None:
    """The job body: compare, rank and record one check in the job's transaction."""
    row = (
        connection.execute(select(analyses).where(analyses.c.id == analysis_id).with_for_update())
        .mappings()
        .first()
    )
    if row is None:
        raise NonRetryableJobError("The related-work check no longer exists.")
    if row["completed_at"] is not None:
        return
    started = now()
    scope = CheckScope(row["scope"], row["scope_department_id"], row["scope_owner_id"])
    target_id: UUID = row["proposal_version_id"]
    corpus_ids = comparison_corpus(connection, scope, exclude_proposal_id=row["proposal_id"])
    texts = revision_texts(connection, [target_id, *corpus_ids])
    target = texts[target_id]
    corpus = [texts[version_id] for version_id in corpus_ids]

    index_version_id = ensure_index_version(connection, embedder.spec, now=started)
    embed_missing(
        connection,
        embedder,
        index_version_id,
        {
            (text.version_id, field): value
            for text in (target, *corpus)
            for field, value in _field_texts(text).items()
        },
        now=started,
    )
    similarities = _similarities(connection, index_version_id, target_id, corpus_ids)

    shared_keywords: dict[UUID, list[str]] = {}
    candidates: list[evidence.Candidate] = []
    for text in corpus:
        shared, overlap = evidence.keyword_overlap(target.keywords, text.keywords)
        shared_keywords[text.version_id] = shared
        scores = similarities.get(text.version_id, {})
        candidates.append(
            evidence.Candidate(
                version_id=text.version_id,
                proposal_id=text.proposal_id,
                saved_at=text.saved_at,
                topic_similarity=scores.get("topic"),
                method_similarity=scores.get("method"),
                keyword_overlap=overlap,
            )
        )
    target_fields = _field_texts(target)
    ranked = evidence.rank(candidates)
    for ordinal, candidate in enumerate(ranked, start=1):
        other_fields = _field_texts(texts[candidate.version_id])
        connection.execute(
            matches.insert().values(
                analysis_id=analysis_id,
                ordinal=ordinal,
                matched_proposal_id=candidate.proposal_id,
                matched_version_id=candidate.version_id,
                score=candidate.score,
                topic_similarity=candidate.topic_similarity,
                method_similarity=candidate.method_similarity,
                topic_terms=evidence.shared_terms(
                    target_fields.get("topic", ""), other_fields.get("topic", "")
                ),
                method_terms=evidence.shared_terms(
                    target_fields.get("method", ""), other_fields.get("method", "")
                ),
                shared_keywords=shared_keywords[candidate.version_id],
                same_research_type=texts[candidate.version_id].research_type
                == target.research_type,
            )
        )
    connection.execute(
        update(analyses)
        .where(analyses.c.id == analysis_id)
        .values(
            index_version_id=index_version_id,
            ranking_version=evidence.RANKING_VERSION,
            corpus=_corpus_snapshot(scope, target, corpus),
            started_at=started,
            completed_at=now(),
        )
    )
    LOGGER.info(
        "related-work check completed",
        extra={
            "analysis_id": str(analysis_id),
            "compared": len(corpus),
            "matches": len(ranked),
        },
    )


# Reading ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class IndexIdentity:
    model_name: str
    model_revision: str
    weights_sha256: str
    dimensions: int
    preprocessing_version: str

    @classmethod
    def of(cls, spec: ModelSpec) -> "IndexIdentity":
        return cls(
            spec.name,
            spec.revision,
            spec.weights_sha256,
            spec.dimensions,
            evidence.PREPROCESSING_VERSION,
        )


@dataclass(frozen=True, slots=True)
class Person:
    id: UUID
    display_name: str


@dataclass(frozen=True, slots=True)
class Provenance:
    index: IndexIdentity
    ranking_version: str
    corpus_definition: str
    corpus_size: int
    corpus_digest: str
    department_name: str | None
    started_at: datetime


@dataclass(frozen=True, slots=True)
class CheckSummary:
    id: UUID
    proposal_id: UUID
    version_id: UUID
    version_number: int
    scope: str
    origin: str
    state: CheckState
    out_of_date: bool
    reference_version_number: int
    requested_at: datetime
    requested_by: Person | None
    completed_at: datetime | None
    failure_reference: str | None
    provenance: Provenance | None


@dataclass(frozen=True, slots=True)
class EvidenceGroup:
    similarity: float | None
    shared_terms: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MatchReport:
    ordinal: int
    proposal_id: UUID
    version_id: UUID
    version_number: int
    title: str
    researcher_name: str | None
    research_type: str
    same_research_type: bool
    status: str
    submitted_at: datetime | None
    saved_at: datetime
    excerpt: str
    topic: EvidenceGroup
    method: EvidenceGroup
    shared_keywords: tuple[str, ...]
    score: float


@dataclass(frozen=True, slots=True)
class CheckReport:
    summary: CheckSummary
    matches: tuple[MatchReport, ...]
    earlier_runs: tuple[CheckSummary, ...]


def _check_rows() -> Select[Any]:
    return (
        select(
            analyses,
            background_jobs.c.status.label("job_status"),
            background_jobs.c.attempts.label("job_attempts"),
            knowledge_index_versions.c.model_name,
            knowledge_index_versions.c.model_revision,
            knowledge_index_versions.c.weights_sha256,
            knowledge_index_versions.c.dimensions,
            knowledge_index_versions.c.preprocessing_version,
        )
        .join(background_jobs, background_jobs.c.id == analyses.c.job_id)
        .outerjoin(
            knowledge_index_versions,
            knowledge_index_versions.c.id == analyses.c.index_version_id,
        )
    )


def _state(row: RowMapping) -> CheckState:
    if row["completed_at"] is not None:
        return "completed"
    status = row["job_status"]
    if status == "queued":
        return "running" if row["job_attempts"] > 0 else "queued"
    if status == "running":
        return "running"
    # A failed job, or a job that finished without completing its check.
    return "failed"


def _summaries(
    connection: Connection,
    rows: Sequence[RowMapping],
    access: Mapping[UUID, ProposalAccess],
    active: IndexIdentity,
) -> list[CheckSummary]:
    numbers = {
        version_id: text.version_number
        for version_id, text in revision_texts(
            connection, list({row["proposal_version_id"] for row in rows})
        ).items()
    }
    names = display_names(
        connection, {row["requested_by"] for row in rows if row["requested_by"] is not None}
    )
    departments: dict[UUID, str | None] = {}
    for row in rows:
        department_id = row["scope_department_id"]
        if row["scope"] == "department" and department_id not in departments:
            department = get_department(connection, department_id)
            departments[department_id] = None if department is None else department.name
    summaries: list[CheckSummary] = []
    for row in rows:
        reference = access[row["proposal_id"]]
        version_number = numbers[row["proposal_version_id"]]
        provenance: Provenance | None = None
        identity: IndexIdentity | None = None
        if row["completed_at"] is not None:
            identity = IndexIdentity(
                row["model_name"],
                row["model_revision"],
                row["weights_sha256"],
                row["dimensions"],
                row["preprocessing_version"],
            )
            corpus = row["corpus"]
            provenance = Provenance(
                index=identity,
                ranking_version=row["ranking_version"],
                corpus_definition=corpus["definition"],
                corpus_size=corpus["size"],
                corpus_digest=corpus["digest"],
                department_name=departments.get(row["scope_department_id"]),
                started_at=row["started_at"],
            )
        requester = row["requested_by"]
        state = _state(row)
        summaries.append(
            CheckSummary(
                id=row["id"],
                proposal_id=row["proposal_id"],
                version_id=row["proposal_version_id"],
                version_number=version_number,
                scope=row["scope"],
                origin=row["origin"],
                state=state,
                out_of_date=version_number < reference.reference_version_number
                or (identity is not None and identity != active),
                reference_version_number=reference.reference_version_number,
                requested_at=row["requested_at"],
                requested_by=None
                if requester is None
                else Person(requester, names.get(requester, "Unknown user")),
                completed_at=row["completed_at"],
                failure_reference=row["id"].hex[:8] if state == "failed" else None,
                provenance=provenance,
            )
        )
    return summaries


def latest_checks(
    connection: Connection,
    principal: Principal,
    proposal_ids: Sequence[UUID],
    *,
    active: IndexIdentity,
) -> dict[UUID, CheckSummary | None]:
    """The latest check of each proposal in the caller's scope, for proposals they may open."""
    access = proposal_access(connection, principal, proposal_ids)
    if not access:
        return {}
    rows = (
        connection.execute(
            _check_rows()
            .where(
                or_(
                    *(
                        and_(analyses.c.proposal_id == proposal_id, _in_scope(item.scope))
                        for proposal_id, item in access.items()
                    )
                )
            )
            .order_by(analyses.c.proposal_id, analyses.c.requested_at.desc(), analyses.c.id)
            .ext(distinct_on(analyses.c.proposal_id))
        )
        .mappings()
        .all()
    )
    latest: dict[UUID, CheckSummary | None] = dict.fromkeys(access)
    for summary in _summaries(connection, rows, access, active):
        latest[summary.proposal_id] = summary
    return latest


def check_summary(
    connection: Connection,
    principal: Principal,
    version_id: UUID,
    analysis_id: UUID,
    *,
    active: IndexIdentity,
) -> CheckSummary:
    """One check of a revision, if it belongs to the caller's scope."""
    access = revision_access(connection, principal, version_id)
    if access is None:
        raise _not_found()
    rows = (
        connection.execute(
            _check_rows().where(
                analyses.c.id == analysis_id,
                analyses.c.proposal_version_id == version_id,
                _in_scope(access.proposal.scope),
            )
        )
        .mappings()
        .all()
    )
    if not rows:
        raise _not_found()
    return _summaries(connection, rows, {access.proposal.proposal_id: access.proposal}, active)[0]


def _excerpt(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= EXCERPT_LENGTH:
        return text
    cut = text.rfind(" ", 0, EXCERPT_LENGTH)
    return text[: cut if cut > 0 else EXCERPT_LENGTH].rstrip(" ,;:") + "…"


def _terms(value: Any) -> tuple[str, ...]:
    return tuple(str(item) for item in value)


def check_report(
    connection: Connection, principal: Principal, version_id: UUID, *, active: IndexIdentity
) -> CheckReport:
    """The latest check of a revision in the caller's scope, with its evidence."""
    access = revision_access(connection, principal, version_id)
    if access is None:
        raise _not_found()
    rows = (
        connection.execute(
            _check_rows()
            .where(
                analyses.c.proposal_version_id == version_id,
                _in_scope(access.proposal.scope),
            )
            .order_by(analyses.c.requested_at.desc(), analyses.c.id)
        )
        .mappings()
        .all()
    )
    if not rows:
        raise CheckRuleError(
            "not_found", "analysis_not_run", "No related-work check has run on this revision."
        )
    summaries = _summaries(connection, rows, {access.proposal.proposal_id: access.proposal}, active)
    latest = summaries[0]
    match_rows = connection.execute(
        select(matches).where(matches.c.analysis_id == latest.id).order_by(matches.c.ordinal)
    ).mappings()
    stored = list(match_rows)
    # A match the reader cannot open now is dropped, and the rest renumbered, so the
    # report never hints that something was withheld.
    references = revision_references(
        connection, principal, [row["matched_version_id"] for row in stored]
    )
    reports: list[MatchReport] = []
    for row in stored:
        reference = references.get(row["matched_version_id"])
        if reference is None:
            continue
        reports.append(
            MatchReport(
                ordinal=len(reports) + 1,
                proposal_id=reference.proposal_id,
                version_id=reference.version_id,
                version_number=reference.version_number,
                title=reference.title,
                researcher_name=reference.researcher_name,
                research_type=reference.research_type,
                same_research_type=row["same_research_type"],
                status=reference.status,
                submitted_at=reference.submitted_at,
                saved_at=reference.saved_at,
                excerpt=_excerpt(reference.abstract),
                topic=EvidenceGroup(row["topic_similarity"], _terms(row["topic_terms"])),
                method=EvidenceGroup(row["method_similarity"], _terms(row["method_terms"])),
                shared_keywords=_terms(row["shared_keywords"]),
                score=row["score"],
            )
        )
    return CheckReport(latest, tuple(reports), tuple(summaries[1:]))
