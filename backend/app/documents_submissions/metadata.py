"""Metadata candidates and their validation (RM-033), as approved on issue #25.

Candidates
- Generated only from COMPLETE processing runs: one result per run and field, FOUND or
  NOT_FOUND. Candidates never change; decisions and supersessions are recorded beside them.
- A candidate is pending until it is decided or superseded, never both.
- Supersession:
  - a retried run of the same version supersedes that version's earlier pending candidates;
  - a submitted version's candidates supersede older pending candidates from submitted
    versions of the same submission, when it is processed or when it is submitted,
    whichever comes last;
  - a version that is not submitted supersedes nothing that was submitted;
  - decided candidates are never superseded.

Validation
- Who may decide: the lead researcher and active co-researchers acting as researchers; the
  department coordinator, faculty administrator and research administrator who can see the
  work, unless they take part in it (then only in their researcher role). Supervisors and
  examiners only read. Everyone else, system administrators included, does not see the work.
- Only candidates from a submitted version can be decided. Reading follows the exact source
  version's visibility: a draft version's candidates are for participants only.
- ACCEPT (not for NOT_FOUND) and CORRECT append a revision of the submission's validated
  metadata for that field; REJECT needs a rationale. The decision, the revision, the audit
  record and a value-free event commit together.
- The order of checks: ``404`` for anything hidden; an idempotent replay (``200``) or a
  reused key (``409``); ``403``; ``422`` for invalid input; ``409`` for a candidate that is
  no longer pending or whose version is not submitted.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, func, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.exc import IntegrityError

from app.documents_submissions.events import submission_metadata_decided
from app.documents_submissions.metadata_extraction import (
    ABSTRACT_MAX,
    EXTRACTOR_NAME,
    EXTRACTOR_VERSION,
    KEYWORD_MAX,
    KEYWORDS_MAX,
    TITLE_MAX,
    extract_metadata,
    normalize_keywords,
)
from app.documents_submissions.tables import (
    document_processing_runs,
    document_processing_texts,
    metadata_candidate_supersessions,
    metadata_candidates,
    metadata_decisions,
    submission_bindings,
    submission_versions,
    submissions,
    validated_submission_metadata,
)
from app.documents_submissions.versions import can_see, get_version
from app.governance_audit.public import record_audit
from app.identity.public import Principal
from app.research_lifecycle.public import WorkAccess, work_access
from app.system.observability import current_correlation_id
from app.system.work import append_outbox_event

MetadataField = Literal["TITLE", "ABSTRACT", "KEYWORDS"]
DecisionKind = Literal["ACCEPT", "CORRECT", "REJECT"]
CandidateStatus = Literal["PENDING", "ACCEPTED", "CORRECTED", "REJECTED", "SUPERSEDED"]
FIELDS: tuple[MetadataField, ...] = ("TITLE", "ABSTRACT", "KEYWORDS")
RATIONALE_MIN = 10
RATIONALE_MAX = 2000
VALIDATOR_AUDIENCES = frozenset(
    {"owner", "co_researcher", "department_coordinator", "faculty_administrator"}
    | {"research_administrator"}
)
STAFF_AUDIENCES = frozenset(
    {"department_coordinator", "faculty_administrator", "research_administrator"}
)
_DECIDED: dict[str, CandidateStatus] = {
    "ACCEPT": "ACCEPTED",
    "CORRECT": "CORRECTED",
    "REJECT": "REJECTED",
}


class MetadataRuleError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = dict(details or {})


def _not_found() -> MetadataRuleError:
    return MetadataRuleError(404, "not_found", "Resource not found.")


def _invalid(
    field: str, message: str, code: str = "metadata_decision_invalid"
) -> MetadataRuleError:
    return MetadataRuleError(
        422, code, message, {"field_errors": [{"field": field, "message": message}]}
    )


@dataclass(frozen=True, slots=True)
class Decision:
    id: UUID
    candidate_id: UUID
    decision: DecisionKind
    corrected_value: str | None
    corrected_keywords: tuple[str, ...] | None
    rationale: str | None
    decided_by: UUID
    decided_as: str | None
    decided_at: datetime
    idempotency_key: str


@dataclass(frozen=True, slots=True)
class Candidate:
    id: UUID
    processing_run_id: UUID
    submission_version_id: UUID
    version_number: int
    submission_id: UUID
    research_work_id: UUID
    field: MetadataField
    outcome: Literal["FOUND", "NOT_FOUND"]
    confidence: Literal["LABELED", "POSITIONAL", "NOT_APPLICABLE"]
    value: str | None
    keywords: tuple[str, ...] | None
    page_number: int | None
    start_offset: int | None
    end_offset: int | None
    extractor_name: str
    extractor_version: str
    created_at: datetime
    # The source version has been submitted, so the candidate can be decided.
    submitted: bool
    decision: Decision | None
    superseded_by: UUID | None
    superseded_at: datetime | None

    @property
    def status(self) -> CandidateStatus:
        if self.decision is not None:
            return _DECIDED[self.decision.decision]
        if self.superseded_by is not None:
            return "SUPERSEDED"
        return "PENDING"


@dataclass(frozen=True, slots=True)
class ValidatedValue:
    id: UUID
    submission_id: UUID
    field: MetadataField
    revision: int
    value: str | None
    keywords: tuple[str, ...] | None
    source_candidate_id: UUID
    decision_id: UUID
    validated_by: UUID
    validated_at: datetime


@dataclass(frozen=True, slots=True)
class SubmissionMetadata:
    submission_id: UUID
    # Current value per field; history holds every revision, newest first.
    current: dict[MetadataField, ValidatedValue]
    history: tuple[ValidatedValue, ...]
    candidates: tuple[Candidate, ...]


def _lock_work(connection: Connection, research_work_id: UUID) -> None:
    """Decisions, supersessions, uploads and bindings of one work queue here."""
    connection.execute(
        select(submissions.c.id)
        .where(submissions.c.research_work_id == research_work_id)
        .order_by(submissions.c.id)
        .with_for_update()
    ).all()


def _keywords(value: object) -> tuple[str, ...] | None:
    if value is None:
        return None
    return tuple(str(item) for item in cast(list[object], value))


def _decision(row: RowMapping) -> Decision:
    return Decision(
        id=row["id"],
        candidate_id=row["candidate_id"],
        decision=cast(DecisionKind, row["decision"]),
        corrected_value=row["corrected_value"],
        corrected_keywords=_keywords(row["corrected_keywords"]),
        rationale=row["rationale"],
        decided_by=row["decided_by"],
        decided_as=row["decided_as"],
        decided_at=row["decided_at"],
        idempotency_key=row["idempotency_key"],
    )


def _load_candidates(connection: Connection, condition: Any) -> list[Candidate]:
    rows = list(
        connection.execute(
            select(
                metadata_candidates,
                submission_versions.c.version_number,
                metadata_candidate_supersessions.c.superseded_by_candidate_id,
                metadata_candidate_supersessions.c.superseded_at,
            )
            .join(
                submission_versions,
                submission_versions.c.id == metadata_candidates.c.submission_version_id,
            )
            .outerjoin(
                metadata_candidate_supersessions,
                metadata_candidate_supersessions.c.candidate_id == metadata_candidates.c.id,
            )
            .where(condition)
            .order_by(
                submission_versions.c.version_number.desc(),
                metadata_candidates.c.created_at.desc(),
            )
        ).mappings()
    )
    ids = [row["id"] for row in rows]
    versions = {row["submission_version_id"] for row in rows}
    decisions = {
        row["candidate_id"]: _decision(row)
        for row in connection.execute(
            select(metadata_decisions).where(metadata_decisions.c.candidate_id.in_(ids))
        ).mappings()
    }
    submitted = set(
        connection.execute(
            select(submission_bindings.c.submission_version_id).where(
                submission_bindings.c.submission_version_id.in_(versions)
            )
        ).scalars()
    )
    order = {field: index for index, field in enumerate(FIELDS)}
    candidates = [
        Candidate(
            id=row["id"],
            processing_run_id=row["processing_run_id"],
            submission_version_id=row["submission_version_id"],
            version_number=row["version_number"],
            submission_id=row["submission_id"],
            research_work_id=row["research_work_id"],
            field=cast(MetadataField, row["field"]),
            outcome=row["outcome"],
            confidence=row["confidence"],
            value=row["extracted_value"],
            keywords=_keywords(row["normalized_keywords"]),
            page_number=row["page_number"],
            start_offset=row["start_offset"],
            end_offset=row["end_offset"],
            extractor_name=row["extractor_name"],
            extractor_version=row["extractor_version"],
            created_at=row["created_at"],
            submitted=row["submission_version_id"] in submitted,
            decision=decisions.get(row["id"]),
            superseded_by=row["superseded_by_candidate_id"],
            superseded_at=row["superseded_at"],
        )
        for row in rows
    ]
    return sorted(
        candidates,
        key=lambda item: (-item.version_number, -item.created_at.timestamp(), order[item.field]),
    )


def get_candidate(connection: Connection, candidate_id: UUID) -> Candidate | None:
    found = _load_candidates(connection, metadata_candidates.c.id == candidate_id)
    return found[0] if found else None


def _supersede(
    connection: Connection,
    older: Iterable[Candidate],
    newer: Mapping[str, Candidate],
    now: datetime,
) -> int:
    rows = [
        {
            "candidate_id": candidate.id,
            "superseded_by_candidate_id": newer[candidate.field].id,
            "superseded_at": now,
        }
        for candidate in older
        if candidate.status == "PENDING" and candidate.field in newer
    ]
    if rows:
        connection.execute(metadata_candidate_supersessions.insert(), rows)
    return len(rows)


def _latest_by_field(candidates: Sequence[Candidate]) -> dict[str, Candidate]:
    """Each field's candidate from the newest run among these, which are newest first."""
    latest: dict[str, Candidate] = {}
    for candidate in candidates:
        latest.setdefault(candidate.field, candidate)
    return latest


def supersede_for_submitted_version(connection: Connection, version_id: UUID, now: datetime) -> int:
    """Once a version is submitted and processed, its candidates replace older pending ones
    from the submission's submitted versions. The caller holds the work's lock."""
    version = get_version(connection, version_id)
    if version is None:
        return 0
    own = _load_candidates(connection, metadata_candidates.c.submission_version_id == version_id)
    if not own or not own[0].submitted:
        return 0
    older = [
        candidate
        for candidate in _load_candidates(
            connection, metadata_candidates.c.submission_id == version.submission_id
        )
        if candidate.submitted and candidate.version_number < version.version_number
    ]
    return _supersede(connection, older, _latest_by_field(own), now)


def generate_candidates(connection: Connection, run_id: UUID, *, now: datetime) -> int:
    """Extract one candidate per field from a COMPLETE run; repeating it adds nothing."""
    run = (
        connection.execute(
            select(
                document_processing_runs.c.status,
                document_processing_runs.c.page_count,
                document_processing_runs.c.submission_version_id,
                submission_versions.c.submission_id,
                submissions.c.research_work_id,
                document_processing_texts.c.normalized_text,
            )
            .join(
                submission_versions,
                submission_versions.c.id == document_processing_runs.c.submission_version_id,
            )
            .join(submissions, submissions.c.id == submission_versions.c.submission_id)
            .join(
                document_processing_texts,
                document_processing_texts.c.processing_run_id == document_processing_runs.c.id,
            )
            .where(document_processing_runs.c.id == run_id)
        )
        .mappings()
        .first()
    )
    if run is None or run["status"] != "COMPLETE":
        return 0
    _lock_work(connection, run["research_work_id"])
    created = 0
    for result in extract_metadata(run["normalized_text"], run["page_count"] or 0):
        inserted = connection.execute(
            postgres_insert(metadata_candidates)
            .values(
                id=uuid4(),
                processing_run_id=run_id,
                submission_version_id=run["submission_version_id"],
                submission_id=run["submission_id"],
                research_work_id=run["research_work_id"],
                field=result.field,
                outcome=result.outcome,
                confidence=result.confidence,
                extracted_value=result.value,
                normalized_keywords=None if result.keywords is None else list(result.keywords),
                page_number=result.page_number,
                start_offset=result.start_offset,
                end_offset=result.end_offset,
                extractor_name=EXTRACTOR_NAME,
                extractor_version=EXTRACTOR_VERSION,
                created_at=now,
            )
            .on_conflict_do_nothing(index_elements=["processing_run_id", "field"])
            .returning(metadata_candidates.c.id)
        )
        created += len(inserted.all())
    if created == 0:
        return 0
    own = _load_candidates(
        connection, metadata_candidates.c.submission_version_id == run["submission_version_id"]
    )
    newest = {
        candidate.field: candidate for candidate in own if candidate.processing_run_id == run_id
    }
    # A retry of the same version replaces that version's earlier pending candidates.
    _supersede(
        connection,
        [candidate for candidate in own if candidate.processing_run_id != run_id],
        newest,
        now,
    )
    supersede_for_submitted_version(connection, run["submission_version_id"], now)
    record_audit(
        connection,
        action="metadata_candidates.generated",
        resource_type="document_processing_run",
        resource_id=run_id,
        actor_user_id=None,
        actor_role=None,
        occurred_at=now,
        details={
            "submission_version_id": str(run["submission_version_id"]),
            "extractor": f"{EXTRACTOR_NAME}/{EXTRACTOR_VERSION}",
            "found": sorted(
                candidate.field for candidate in newest.values() if candidate.outcome == "FOUND"
            ),
        },
    )
    return created


def _validated(row: RowMapping) -> ValidatedValue:
    return ValidatedValue(
        id=row["id"],
        submission_id=row["submission_id"],
        field=cast(MetadataField, row["field"]),
        revision=row["revision"],
        value=row["value"],
        keywords=_keywords(row["normalized_keywords"]),
        source_candidate_id=row["source_candidate_id"],
        decision_id=row["decision_id"],
        validated_by=row["validated_by"],
        validated_at=row["validated_at"],
    )


def work_metadata(
    connection: Connection, access: WorkAccess, submission_ids: Sequence[UUID]
) -> list[SubmissionMetadata]:
    """Validated metadata and the candidates this viewer may see, per submission."""
    history_rows = connection.execute(
        select(validated_submission_metadata)
        .where(validated_submission_metadata.c.submission_id.in_(list(submission_ids)))
        .order_by(validated_submission_metadata.c.revision.desc())
    ).mappings()
    history: dict[UUID, list[ValidatedValue]] = {
        submission_id: [] for submission_id in submission_ids
    }
    for row in history_rows:
        history[row["submission_id"]].append(_validated(row))
    candidates: dict[UUID, list[Candidate]] = {
        submission_id: [] for submission_id in submission_ids
    }
    for candidate in _load_candidates(
        connection, metadata_candidates.c.submission_id.in_(list(submission_ids))
    ):
        if access.as_participant or candidate.submitted:
            candidates[candidate.submission_id].append(candidate)
    found: list[SubmissionMetadata] = []
    for submission_id in submission_ids:
        current: dict[MetadataField, ValidatedValue] = {}
        for value in history[submission_id]:
            current.setdefault(value.field, value)
        found.append(
            SubmissionMetadata(
                submission_id=submission_id,
                current=current,
                history=tuple(history[submission_id]),
                candidates=tuple(candidates[submission_id]),
            )
        )
    return found


def validation_refusal(access: WorkAccess) -> MetadataRuleError | None:
    """Why this viewer may not validate the work's metadata, or None if they may."""
    if access.audience not in VALIDATOR_AUDIENCES:
        return MetadataRuleError(
            403,
            "metadata_validation_not_permitted",
            "Supervisors and examiners can read these suggestions but not validate them.",
        )
    if access.audience in STAFF_AUDIENCES and access.participates:
        return MetadataRuleError(
            403,
            "metadata_self_validation_forbidden",
            "You take part in this work, so you validate its metadata in your Researcher role.",
        )
    return None


def visible_candidate(
    connection: Connection, principal: Principal, candidate_id: UUID, *, now: datetime
) -> tuple[Candidate, WorkAccess]:
    candidate = get_candidate(connection, candidate_id)
    if candidate is None:
        raise _not_found()
    access = work_access(connection, principal, candidate.research_work_id, now=now)
    version = get_version(connection, candidate.submission_version_id)
    if access is None or version is None or not can_see(access, version):
        raise _not_found()
    return candidate, access


@dataclass(frozen=True, slots=True)
class DecisionInput:
    decision: DecisionKind
    corrected_value: str | None
    corrected_keywords: tuple[str, ...] | None
    rationale: str | None


def _text(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    return text or None


def normalized_input(
    decision: DecisionKind,
    *,
    corrected_value: str | None,
    corrected_keywords: Sequence[str] | None,
    rationale: str | None,
) -> DecisionInput:
    return DecisionInput(
        decision=decision,
        corrected_value=_text(corrected_value),
        corrected_keywords=None
        if corrected_keywords is None
        else normalize_keywords(list(corrected_keywords)),
        rationale=_text(rationale),
    )


def _check_input(candidate: Candidate, given: DecisionInput) -> None:
    if given.rationale is not None and len(given.rationale) > RATIONALE_MAX:
        raise _invalid("rationale", f"Keep the rationale to {RATIONALE_MAX:,} characters or fewer.")
    if given.decision == "REJECT":
        if given.rationale is None or len(given.rationale) < RATIONALE_MIN:
            raise _invalid(
                "rationale", f"Explain the rejection in at least {RATIONALE_MIN} characters."
            )
        if given.corrected_value is not None or given.corrected_keywords is not None:
            raise _invalid("corrected_value", "A rejection doesn't take a corrected value.")
        return
    if given.decision == "ACCEPT":
        if candidate.outcome == "NOT_FOUND":
            raise _invalid(
                "decision",
                "Nothing was found to accept. Correct it with a value, or reject it.",
                code="metadata_nothing_to_accept",
            )
        if given.corrected_value is not None or given.corrected_keywords is not None:
            raise _invalid("corrected_value", "Accepting keeps the suggestion as it is.")
        return
    if candidate.field == "KEYWORDS":
        if given.corrected_value is not None:
            raise _invalid("corrected_keywords", "Give the corrected keywords as a list.")
        keywords = given.corrected_keywords or ()
        if not keywords:
            raise _invalid("corrected_keywords", "Enter at least one keyword.")
        if len(keywords) > KEYWORDS_MAX:
            raise _invalid("corrected_keywords", f"Keep to {KEYWORDS_MAX} keywords or fewer.")
        if any(len(keyword) > KEYWORD_MAX for keyword in keywords):
            raise _invalid(
                "corrected_keywords", f"Keep each keyword to {KEYWORD_MAX} characters or fewer."
            )
        return
    if given.corrected_keywords is not None:
        raise _invalid("corrected_value", "Give the corrected value as text.")
    limit = TITLE_MAX if candidate.field == "TITLE" else ABSTRACT_MAX
    if given.corrected_value is None:
        raise _invalid("corrected_value", "Enter the corrected value.")
    if len(given.corrected_value) > limit:
        raise _invalid("corrected_value", f"Keep it to {limit:,} characters or fewer.")


def _same_request(existing: Decision, candidate_id: UUID, given: DecisionInput) -> bool:
    return (
        existing.candidate_id == candidate_id
        and existing.decision == given.decision
        and existing.corrected_value == given.corrected_value
        and existing.corrected_keywords == given.corrected_keywords
        and existing.rationale == given.rationale
    )


def _keyed(connection: Connection, principal: Principal, key: str) -> Decision | None:
    row = (
        connection.execute(
            select(metadata_decisions).where(
                metadata_decisions.c.decided_by == principal.user_id,
                metadata_decisions.c.idempotency_key == key,
            )
        )
        .mappings()
        .first()
    )
    return None if row is None else _decision(row)


def validated_for_decision(connection: Connection, decision_id: UUID) -> ValidatedValue | None:
    row = (
        connection.execute(
            select(validated_submission_metadata).where(
                validated_submission_metadata.c.decision_id == decision_id
            )
        )
        .mappings()
        .first()
    )
    return None if row is None else _validated(row)


def decide(
    connection: Connection,
    principal: Principal,
    candidate_id: UUID,
    given: DecisionInput,
    *,
    idempotency_key: str,
    now: datetime,
) -> tuple[Decision, ValidatedValue | None, bool]:
    """Record one decision; returns it, any new validated revision, and whether it is new."""
    candidate, access = visible_candidate(connection, principal, candidate_id, now=now)
    _lock_work(connection, candidate.research_work_id)
    keyed = _keyed(connection, principal, idempotency_key)
    if keyed is not None:
        if _same_request(keyed, candidate_id, given):
            return keyed, validated_for_decision(connection, keyed.id), False
        raise MetadataRuleError(
            409,
            "idempotency_key_reused",
            "This idempotency key was already used for a different request.",
        )
    refused = validation_refusal(access)
    if refused is not None:
        raise refused
    _check_input(candidate, given)
    # Re-read under the lock: another decision or a supersession may have just landed.
    current = get_candidate(connection, candidate_id)
    assert current is not None
    if current.status != "PENDING":
        raise MetadataRuleError(
            409,
            "metadata_candidate_superseded"
            if current.status == "SUPERSEDED"
            else "metadata_candidate_decided",
            "A newer suggestion replaced this one. Decide the newer one instead."
            if current.status == "SUPERSEDED"
            else "This suggestion was already decided.",
            {"status": current.status},
        )
    if not current.submitted:
        raise MetadataRuleError(
            409,
            "metadata_candidate_not_submitted",
            "Suggestions from a version that hasn't been submitted can't be validated yet.",
        )
    decision_id = uuid4()
    actor_role = None if principal.active_role is None else principal.active_role.role_code
    try:
        with connection.begin_nested():
            connection.execute(
                metadata_decisions.insert().values(
                    id=decision_id,
                    candidate_id=candidate_id,
                    decision=given.decision,
                    corrected_value=given.corrected_value,
                    corrected_keywords=None
                    if given.corrected_keywords is None
                    else list(given.corrected_keywords),
                    rationale=given.rationale,
                    decided_by=principal.user_id,
                    decided_as=actor_role,
                    decided_at=now,
                    idempotency_key=idempotency_key,
                )
            )
    except IntegrityError as error:
        raise MetadataRuleError(
            409, "metadata_candidate_decided", "This suggestion was already decided."
        ) from error
    revision: int | None = None
    if given.decision != "REJECT":
        revision = (
            connection.execute(
                select(func.coalesce(func.max(validated_submission_metadata.c.revision), 0)).where(
                    validated_submission_metadata.c.submission_id == candidate.submission_id,
                    validated_submission_metadata.c.field == candidate.field,
                )
            ).scalar_one()
            + 1
        )
        if candidate.field == "KEYWORDS":
            keywords = (
                given.corrected_keywords if given.decision == "CORRECT" else candidate.keywords
            )
            value = None
        else:
            keywords = None
            value = given.corrected_value if given.decision == "CORRECT" else candidate.value
        connection.execute(
            validated_submission_metadata.insert().values(
                id=uuid4(),
                submission_id=candidate.submission_id,
                research_work_id=candidate.research_work_id,
                field=candidate.field,
                revision=revision,
                value=value,
                normalized_keywords=None if keywords is None else list(keywords),
                source_candidate_id=candidate_id,
                decision_id=decision_id,
                validated_by=principal.user_id,
                validated_at=now,
            )
        )
    record_audit(
        connection,
        action=f"metadata_candidate.{_DECIDED[given.decision].lower()}",
        resource_type="metadata_candidate",
        resource_id=candidate_id,
        actor_user_id=principal.user_id,
        actor_role=actor_role,
        occurred_at=now,
        details={
            "research_work_id": str(candidate.research_work_id),
            "submission_id": str(candidate.submission_id),
            "submission_version_id": str(candidate.submission_version_id),
            "field": candidate.field,
            "decision": given.decision,
            "validated_revision": revision,
            "rationale_recorded": given.rationale is not None,
        },
    )
    correlation = current_correlation_id()
    append_outbox_event(
        connection,
        submission_metadata_decided(
            candidate_id=candidate_id,
            decision_id=decision_id,
            submission_id=candidate.submission_id,
            research_work_id=candidate.research_work_id,
            field=candidate.field,
            decision=given.decision,
            validated_revision=revision,
            actor_user_id=principal.user_id,
            decided_at=now,
            correlation_id=UUID(correlation) if correlation is not None else decision_id,
        ),
        now=now,
    )
    decided = _keyed(connection, principal, idempotency_key)
    assert decided is not None
    return decided, validated_for_decision(connection, decision_id), True
