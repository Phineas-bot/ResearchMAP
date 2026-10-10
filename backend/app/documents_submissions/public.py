"""What other parts of ResearchMAP may use from documents and submissions.

- Modules that attach behavior to ResearchOutputs read them here (RM-062).
- The submission orchestrator binds the exact version a submission transition submits,
  and reads the binding back for an idempotent retry (RM-031). Nothing here widens who
  may see a version: that stays in ``versions``.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import Connection, func, select

from app.documents_submissions.historical import (
    HISTORICAL_REQUIREMENT,
    ImportedDocument,
    ImportedFileError,
    import_historical_version,
    place_imported_file,
)
from app.documents_submissions.outputs import OutputRuleError, ResearchOutput, get_output
from app.documents_submissions.settings import SubmissionSettings
from app.documents_submissions.storage import (
    SubmissionFileStore,
    TooLarge,
    file_sha256,
    new_storage_id,
    read_chunks,
)
from app.documents_submissions.tables import (
    document_processing_runs,
    document_processing_texts,
    extracted_references,
    extracted_sections,
    metadata_candidates,
    research_outputs,
    submission_bindings,
    submission_requirements,
    submission_versions,
    submissions,
    validated_submission_metadata,
)
from app.documents_submissions.upload_stream import ReceivedUpload, UploadMalformed, receive_upload
from app.documents_submissions.validation import AcceptedFile, FileRejected, validate_upload
from app.documents_submissions.versions import (
    Binding,
    SubmissionRuleError,
    bind_version,
    binding_at,
    get_version,
    submission_access,
    visible_version,
)
from app.identity.public import Principal
from app.research_lifecycle.public import WorkAccess, work_scope


@dataclass(frozen=True, slots=True)
class RepositoryOutputTarget:
    id: UUID
    research_work_id: UUID
    output_type: str
    owner_user_id: UUID
    can_manage_repository: bool


@dataclass(frozen=True, slots=True)
class GraphOutputSource:
    """One authoritative ResearchOutput exposed without its optional research content."""

    output_id: UUID
    output_type: str


@dataclass(frozen=True, slots=True)
class PublicationVersionSource:
    """An exact immutable file a visible publication request may bind."""

    submission_version_id: UUID
    research_work_id: UUID
    version_number: int
    storage_id: str
    original_filename: str
    media_type: str
    sha256: str
    scan_status: str


def publication_version_source(
    connection: Connection,
    principal: Principal,
    version_id: UUID,
    *,
    now: datetime,
) -> PublicationVersionSource | None:
    """Return source provenance only when the principal may see the exact version."""
    try:
        version, _access = visible_version(connection, principal, version_id, now=now)
    except SubmissionRuleError:
        return None
    return PublicationVersionSource(
        submission_version_id=version.id,
        research_work_id=version.research_work_id,
        version_number=version.version_number,
        storage_id=version.storage_id,
        original_filename=version.original_filename,
        media_type=version.media_type,
        sha256=version.sha256,
        scan_status=version.scan_status,
    )


def lock_publication_output(
    connection: Connection,
    principal: Principal,
    output_id: UUID,
    *,
    now: datetime,
) -> tuple[ResearchOutput, WorkAccess]:
    """Serialize publication requests for one output, then enforce its visibility."""
    connection.execute(
        select(research_outputs.c.id).where(research_outputs.c.id == output_id).with_for_update()
    ).first()
    return get_output(connection, principal, output_id, now=now)


def graph_outputs(connection: Connection, research_work_id: UUID) -> tuple[GraphOutputSource, ...]:
    """Stable output facts for the RM-051 projection boundary."""
    rows = connection.execute(
        select(research_outputs.c.id, research_outputs.c.output_type)
        .where(research_outputs.c.research_work_id == research_work_id)
        .order_by(research_outputs.c.id)
    )
    return tuple(GraphOutputSource(row.id, row.output_type) for row in rows)


@dataclass(frozen=True, slots=True)
class OutputSummary:
    """A recorded output's type and title, without its description or files (RM-061)."""

    id: UUID
    research_work_id: UUID
    output_type: str
    title: str


def output_summaries(
    connection: Connection, research_work_ids: Sequence[UUID]
) -> dict[UUID, tuple[OutputSummary, ...]]:
    """Recorded outputs of works the caller has already authorized, oldest first."""
    if not research_work_ids:
        return {}
    rows = connection.execute(
        select(
            research_outputs.c.id,
            research_outputs.c.research_work_id,
            research_outputs.c.output_type,
            research_outputs.c.title,
        )
        .where(research_outputs.c.research_work_id.in_(set(research_work_ids)))
        .order_by(research_outputs.c.created_at, research_outputs.c.id)
    )
    found: dict[UUID, list[OutputSummary]] = {}
    for row in rows:
        found.setdefault(row.research_work_id, []).append(
            OutputSummary(row.id, row.research_work_id, row.output_type, row.title)
        )
    return {work_id: tuple(items) for work_id, items in found.items()}


@dataclass(frozen=True, slots=True)
class AdvisorySpan:
    ordinal: int
    text: str
    page_number: int | None
    start_offset: int
    end_offset: int
    validation_state: str


@dataclass(frozen=True, slots=True)
class ComplianceSource:
    submission_version_id: UUID
    submission_id: UUID
    research_work_id: UUID
    faculty_id: UUID
    research_type: str
    submission_requirement_code: str
    media_type: str
    source_sha256: str
    submitted_at: datetime | None
    processing_run_id: UUID
    text_sha256: str
    page_count: int | None
    sections: tuple[AdvisorySpan, ...]
    references: tuple[AdvisorySpan, ...]
    # The run's normalized text; PDF pages are joined by "\n\f\n" (RM-107).
    text: str = ""


@dataclass(frozen=True, slots=True)
class SimilaritySource:
    """Exact submitted file and active COMPLETE extraction used by similarity."""

    submission_version_id: UUID
    submission_id: UUID
    research_work_id: UUID
    faculty_id: UUID
    source_sha256: str
    processing_run_id: UUID
    text_sha256: str
    submitted_at: datetime


@dataclass(frozen=True, slots=True)
class SimilarityCorpus:
    members: tuple[SimilaritySource, ...]
    same_document_exclusions: int


@dataclass(frozen=True, slots=True)
class SearchSource:
    """Exact submitted source plus authoritative current validated metadata."""

    submission_version_id: UUID
    submission_id: UUID
    research_work_id: UUID
    processing_run_id: UUID
    source_sha256: str
    text_sha256: str
    submitted_at: datetime
    title: str
    abstract: str
    keywords: tuple[str, ...]
    metadata_provenance: dict[str, dict[str, str | int]]


@dataclass(frozen=True, slots=True)
class ReviewSource:
    """Immutable file identity and binding provenance for an academic review."""

    submission_binding_id: UUID
    submission_version_id: UUID
    submission_id: UUID
    research_work_id: UUID
    workflow_revision: int
    action: str
    bound_at: datetime
    version_number: int
    filename: str
    media_type: str
    size_bytes: int
    sha256: str


def review_source_at_revision(
    connection: Connection, research_work_id: UUID, workflow_revision: int
) -> ReviewSource | None:
    """The exact submitted file bound at this workflow revision, without authorization."""
    row = (
        connection.execute(
            select(submission_bindings).where(
                submission_bindings.c.research_work_id == research_work_id,
                submission_bindings.c.workflow_revision == workflow_revision,
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    version = get_version(connection, row["submission_version_id"])
    if version is None:
        return None
    return ReviewSource(
        submission_binding_id=row["id"],
        submission_version_id=version.id,
        submission_id=version.submission_id,
        research_work_id=version.research_work_id,
        workflow_revision=row["workflow_revision"],
        action=row["action"],
        bound_at=row["bound_at"],
        version_number=version.version_number,
        filename=version.original_filename,
        media_type=version.media_type,
        size_bytes=version.size_bytes,
        sha256=version.sha256,
    )


def review_source_for_review_revision(
    connection: Connection, research_work_id: UUID, workflow_revision: int
) -> ReviewSource | None:
    """Latest exact version binding available when a review stage was entered."""
    binding_revision = connection.execute(
        select(submission_bindings.c.workflow_revision)
        .where(
            submission_bindings.c.research_work_id == research_work_id,
            submission_bindings.c.workflow_revision <= workflow_revision,
        )
        .order_by(submission_bindings.c.workflow_revision.desc())
        .limit(1)
    ).scalar_one_or_none()
    return (
        None
        if binding_revision is None
        else review_source_at_revision(connection, research_work_id, binding_revision)
    )


def visible_review_source(
    connection: Connection, principal: Principal, binding_id: UUID, *, now: datetime
) -> tuple[ReviewSource, WorkAccess] | None:
    """Exact binding identity only when its submitted version remains visible."""
    row = (
        connection.execute(
            select(submission_bindings).where(submission_bindings.c.id == binding_id)
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    try:
        version, access = visible_version(
            connection, principal, row["submission_version_id"], now=now
        )
    except SubmissionRuleError:
        return None
    source = review_source_at_revision(
        connection, row["research_work_id"], row["workflow_revision"]
    )
    return (
        None
        if source is None
        or source.submission_binding_id != binding_id
        or source.submission_version_id != version.id
        else (source, access)
    )


def repository_output_target(
    connection: Connection, principal: Principal, output_id: UUID, *, now: datetime
) -> RepositoryOutputTarget | None:
    """Return an output only when visible; repository mutation belongs to its work owner."""
    try:
        output, access = get_output(connection, principal, output_id, now=now)
    except OutputRuleError as error:
        if error.kind == "not_found":
            return None
        raise
    return RepositoryOutputTarget(
        id=output.id,
        research_work_id=output.research_work_id,
        output_type=output.output_type,
        owner_user_id=access.owner_user_id,
        can_manage_repository=(
            access.audience == "owner" and principal.user_id == access.owner_user_id
        ),
    )


def compliance_source(connection: Connection, version_id: UUID) -> ComplianceSource | None:
    """Exact COMPLETE extraction and scope needed by deterministic compliance."""
    row = (
        connection.execute(
            select(
                submission_versions.c.id,
                submission_versions.c.submission_id,
                submission_versions.c.media_type,
                submission_versions.c.sha256,
                submissions.c.research_work_id,
                submission_requirements.c.code.label("requirement_code"),
                document_processing_runs.c.id.label("processing_run_id"),
                document_processing_runs.c.text_sha256,
                document_processing_runs.c.page_count,
                func.min(submission_bindings.c.bound_at).label("submitted_at"),
            )
            .join(submissions, submissions.c.id == submission_versions.c.submission_id)
            .join(
                submission_requirements,
                submission_requirements.c.id == submissions.c.requirement_definition_id,
            )
            .join(
                document_processing_runs,
                document_processing_runs.c.submission_version_id == submission_versions.c.id,
            )
            .outerjoin(
                submission_bindings,
                submission_bindings.c.submission_version_id == submission_versions.c.id,
            )
            .where(
                submission_versions.c.id == version_id,
                document_processing_runs.c.status == "COMPLETE",
                document_processing_runs.c.active_for_retrieval.is_(True),
            )
            .group_by(
                submission_versions.c.id,
                submissions.c.research_work_id,
                submission_requirements.c.code,
                document_processing_runs.c.id,
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    scope = work_scope(connection, row["research_work_id"])
    if scope is None:
        return None
    sections = connection.execute(
        select(extracted_sections)
        .where(extracted_sections.c.processing_run_id == row["processing_run_id"])
        .order_by(extracted_sections.c.ordinal)
    ).mappings()
    references = connection.execute(
        select(extracted_references)
        .where(extracted_references.c.processing_run_id == row["processing_run_id"])
        .order_by(extracted_references.c.ordinal)
    ).mappings()
    text = connection.execute(
        select(document_processing_texts.c.normalized_text).where(
            document_processing_texts.c.processing_run_id == row["processing_run_id"]
        )
    ).scalar_one_or_none()
    return ComplianceSource(
        submission_version_id=row["id"],
        submission_id=row["submission_id"],
        research_work_id=row["research_work_id"],
        faculty_id=scope.faculty_id,
        research_type=scope.research_type,
        submission_requirement_code=row["requirement_code"],
        media_type=row["media_type"],
        source_sha256=row["sha256"],
        submitted_at=row["submitted_at"],
        processing_run_id=row["processing_run_id"],
        text_sha256=row["text_sha256"],
        page_count=row["page_count"],
        sections=tuple(
            AdvisorySpan(
                ordinal=item["ordinal"],
                text=item["title"],
                page_number=item["page_number"],
                start_offset=item["start_offset"],
                end_offset=item["end_offset"],
                validation_state=item["validation_state"],
            )
            for item in sections
        ),
        references=tuple(
            AdvisorySpan(
                ordinal=item["ordinal"],
                text=item["reference_text"],
                page_number=item["page_number"],
                start_offset=item["start_offset"],
                end_offset=item["end_offset"],
                validation_state=item["validation_state"],
            )
            for item in references
        ),
        text=text or "",
    )


@dataclass(frozen=True, slots=True)
class ProcessedVersion:
    submission_version_id: UUID
    version_number: int
    processing_run_id: UUID


def processed_versions(connection: Connection, submission_id: UUID) -> tuple[ProcessedVersion, ...]:
    """A submission's versions with an active COMPLETE extraction, oldest first (RM-081).

    Identity only: callers apply exact-version visibility before reading any text.
    """
    rows = connection.execute(
        select(
            submission_versions.c.id,
            submission_versions.c.version_number,
            document_processing_runs.c.id.label("processing_run_id"),
        )
        .join(
            document_processing_runs,
            document_processing_runs.c.submission_version_id == submission_versions.c.id,
        )
        .where(
            submission_versions.c.submission_id == submission_id,
            document_processing_runs.c.status == "COMPLETE",
            document_processing_runs.c.active_for_retrieval.is_(True),
        )
        .order_by(submission_versions.c.version_number)
    )
    return tuple(
        ProcessedVersion(row.id, row.version_number, row.processing_run_id) for row in rows
    )


def version_numbers(connection: Connection, version_ids: Sequence[UUID]) -> dict[UUID, int]:
    """Version numbers for versions the caller has already authorized (RM-081)."""
    if not version_ids:
        return {}
    rows = connection.execute(
        select(submission_versions.c.id, submission_versions.c.version_number).where(
            submission_versions.c.id.in_(set(version_ids))
        )
    )
    return {row.id: row.version_number for row in rows}


def visible_compliance_source(
    connection: Connection, principal: Principal, version_id: UUID, *, now: datetime
) -> tuple[ComplianceSource, WorkAccess] | None:
    """A compliance source only when the exact SubmissionVersion is visible."""
    try:
        _version, access = visible_version(connection, principal, version_id, now=now)
    except SubmissionRuleError:
        return None
    source = compliance_source(connection, version_id)
    return None if source is None else (source, access)


def similarity_source(connection: Connection, version_id: UUID) -> SimilaritySource | None:
    """Return only an exact bound version with its active COMPLETE extraction."""
    source = compliance_source(connection, version_id)
    if source is None or source.submitted_at is None:
        return None
    return SimilaritySource(
        submission_version_id=source.submission_version_id,
        submission_id=source.submission_id,
        research_work_id=source.research_work_id,
        faculty_id=source.faculty_id,
        source_sha256=source.source_sha256,
        processing_run_id=source.processing_run_id,
        text_sha256=source.text_sha256,
        submitted_at=source.submitted_at,
    )


def similarity_corpus(connection: Connection, target: SimilaritySource) -> SimilarityCorpus:
    """Freeze eligible same-faculty sources and explain same-document exclusions.

    A document is the Submission aggregate: all of its immutable versions are
    excluded. Cross-faculty, unbound and incomplete sources never become members.
    """
    candidate_ids = connection.execute(
        select(submission_versions.c.id)
        .join(
            submission_bindings,
            submission_bindings.c.submission_version_id == submission_versions.c.id,
        )
        .join(
            document_processing_runs,
            document_processing_runs.c.submission_version_id == submission_versions.c.id,
        )
        .where(
            document_processing_runs.c.status == "COMPLETE",
            document_processing_runs.c.active_for_retrieval.is_(True),
        )
        .distinct()
        .order_by(submission_versions.c.id)
    ).scalars()
    candidates: list[SimilaritySource] = []
    for version_id in candidate_ids:
        source = similarity_source(connection, version_id)
        if source is not None:
            candidates.append(source)
    return select_similarity_members(target, candidates)


def search_source(connection: Connection, version_id: UUID) -> SearchSource | None:
    """Build the safe input for one exact submitted search projection."""
    exact = similarity_source(connection, version_id)
    if exact is None:
        return None
    scope = work_scope(connection, exact.research_work_id)
    if scope is None:
        return None
    rows = connection.execute(
        select(
            validated_submission_metadata,
            metadata_candidates.c.submission_version_id.label("metadata_source_version_id"),
        )
        .join(
            metadata_candidates,
            metadata_candidates.c.id == validated_submission_metadata.c.source_candidate_id,
        )
        .where(validated_submission_metadata.c.submission_id == exact.submission_id)
        .order_by(
            validated_submission_metadata.c.field,
            validated_submission_metadata.c.revision.desc(),
        )
    ).mappings()
    current: dict[str, str | list[object]] = {}
    provenance: dict[str, dict[str, str | int]] = {}
    for row in rows:
        field = str(row["field"])
        if field in current:
            continue
        current[field] = (
            list(row["normalized_keywords"]) if field == "KEYWORDS" else str(row["value"])
        )
        provenance[field] = {
            "revision": int(row["revision"]),
            "validated_record_id": str(row["id"]),
            "source_submission_version_id": str(row["metadata_source_version_id"]),
            "validated_at": row["validated_at"].isoformat(),
        }
    keyword_value = current.get("KEYWORDS", [])
    return SearchSource(
        submission_version_id=exact.submission_version_id,
        submission_id=exact.submission_id,
        research_work_id=exact.research_work_id,
        processing_run_id=exact.processing_run_id,
        source_sha256=exact.source_sha256,
        text_sha256=exact.text_sha256,
        submitted_at=exact.submitted_at,
        title=str(current.get("TITLE", scope.title)),
        abstract=str(current.get("ABSTRACT", "")),
        keywords=(
            tuple(str(item) for item in keyword_value) if isinstance(keyword_value, list) else ()
        ),
        metadata_provenance=provenance,
    )


def search_sources_for_submission(
    connection: Connection, submission_id: UUID
) -> tuple[SearchSource, ...]:
    version_ids = connection.execute(
        select(submission_bindings.c.submission_version_id)
        .join(
            submission_versions,
            submission_versions.c.id == submission_bindings.c.submission_version_id,
        )
        .where(submission_versions.c.submission_id == submission_id)
        .order_by(submission_bindings.c.bound_at.desc())
    ).scalars()
    return tuple(
        source
        for version_id in version_ids
        if (source := search_source(connection, version_id)) is not None
    )


def searchable_version_ids(connection: Connection) -> tuple[UUID, ...]:
    """Every submitted version with an active COMPLETE extraction (RM-091 recovery).

    Identity only, for rebuilding and reconciling the search projection; each one is
    still read through ``search_source``.
    """
    return tuple(
        connection.execute(
            select(submission_versions.c.id)
            .join(
                document_processing_runs,
                document_processing_runs.c.submission_version_id == submission_versions.c.id,
            )
            .where(
                document_processing_runs.c.status == "COMPLETE",
                document_processing_runs.c.active_for_retrieval.is_(True),
                select(submission_bindings.c.submission_version_id)
                .where(submission_bindings.c.submission_version_id == submission_versions.c.id)
                .exists(),
            )
            .distinct()
            .order_by(submission_versions.c.id)
        ).scalars()
    )


def select_similarity_members(
    target: SimilaritySource, candidates: list[SimilaritySource]
) -> SimilarityCorpus:
    """Pure corpus policy used by the database boundary and its contract tests."""
    members: list[SimilaritySource] = []
    excluded = 0
    for source in candidates:
        if source.faculty_id != target.faculty_id:
            continue
        if source.submission_version_id == target.submission_version_id:
            continue
        if source.submission_id == target.submission_id:
            excluded += 1
            continue
        members.append(source)
    return SimilarityCorpus(tuple(members), excluded)


def submission_version_access(
    connection: Connection, principal: Principal, version_id: UUID, *, now: datetime
) -> WorkAccess | None:
    """The exact source version's visibility decision, without exposing internal rows."""
    try:
        _version, access = visible_version(connection, principal, version_id, now=now)
    except SubmissionRuleError:
        return None
    return access


class StoredFileIntegrityError(Exception):
    """The stored file is missing or no longer matches its recorded checksum."""


def verified_clean_file(store: SubmissionFileStore, storage_id: str, sha256: str) -> Path:
    """The clean stored file, only while it still matches the checksum recorded for it.

    Publication (RM-071) serves an approved file through this; it never sees storage paths
    or quarantined files otherwise.
    """
    path = store.path(storage_id, "clean")
    if not path.is_file() or file_sha256(path) != sha256:
        raise StoredFileIntegrityError
    return path


__all__ = [
    "HISTORICAL_REQUIREMENT",
    "AcceptedFile",
    "FileRejected",
    "ImportedDocument",
    "ImportedFileError",
    "ReceivedUpload",
    "SubmissionSettings",
    "TooLarge",
    "UploadMalformed",
    "existing_version_checksums",
    "file_sha256",
    "import_historical_version",
    "new_storage_id",
    "place_imported_file",
    "processing_states",
    "receive_upload",
    "validate_upload",
    "ProcessedVersion",
    "processed_versions",
    "version_numbers",
    "StoredFileIntegrityError",
    "SubmissionFileStore",
    "read_chunks",
    "verified_clean_file",
    "AdvisorySpan",
    "Binding",
    "ComplianceSource",
    "SimilarityCorpus",
    "SimilaritySource",
    "SearchSource",
    "RepositoryOutputTarget",
    "GraphOutputSource",
    "PublicationVersionSource",
    "ReviewSource",
    "SubmissionRuleError",
    "bind_version",
    "binding_at",
    "compliance_source",
    "repository_output_target",
    "graph_outputs",
    "lock_publication_output",
    "publication_version_source",
    "review_source_at_revision",
    "submission_access",
    "submission_version_access",
    "similarity_corpus",
    "similarity_source",
    "select_similarity_members",
    "search_source",
    "search_sources_for_submission",
    "searchable_version_ids",
    "visible_compliance_source",
    "visible_review_source",
]


def existing_version_checksums(connection: Connection, sha256s: Sequence[str]) -> set[str]:
    """Which of these file checksums an existing version already has (RM-082 duplicates).

    Checksums only: callers learn that the content exists, never where or whose it is.
    """
    if not sha256s:
        return set()
    return set(
        connection.execute(
            select(submission_versions.c.sha256)
            .where(submission_versions.c.sha256.in_(set(sha256s)))
            .distinct()
        ).scalars()
    )


def processing_states(connection: Connection, version_ids: Sequence[UUID]) -> dict[UUID, str]:
    """The newest text-processing run's status for each version, for import status."""
    if not version_ids:
        return {}
    rows = connection.execute(
        select(document_processing_runs.c.submission_version_id, document_processing_runs.c.status)
        .where(document_processing_runs.c.submission_version_id.in_(set(version_ids)))
        .order_by(
            document_processing_runs.c.submission_version_id,
            document_processing_runs.c.queued_at.desc(),
            document_processing_runs.c.id.desc(),
        )
    )
    states: dict[UUID, str] = {}
    for version_id, status in rows:
        states.setdefault(version_id, status)
    return states
