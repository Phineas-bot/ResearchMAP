from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.system.database import metadata

_TIMESTAMP = DateTime(timezone=True)
_JSON = JSON().with_variant(JSONB(), "postgresql")

# The baseline's output types (docs/baseline/b-domain-and-data-design.md, section 6.1).
# Which of them a research type may use is decided in ``outputs``.
OUTPUT_TYPES = (
    "THESIS",
    "DISSERTATION",
    "ARTICLE",
    "DATASET",
    "SOFTWARE",
    "POSTER",
    "PRESENTATION",
)

# What a workflow-template version requires to be delivered, and at which stage. Pinned to
# the template version and kept apart from the immutable template rows; a PostgreSQL
# trigger makes these definitions immutable too.
submission_requirements = Table(
    "submission_requirements",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("template_id", Uuid(), ForeignKey("workflow_templates.id"), nullable=False),
    Column("stage_code", String(40), nullable=False),
    Column("code", String(40), nullable=False),
    Column("label", String(120), nullable=False),
    Column("sequence", Integer(), nullable=False),
    UniqueConstraint("template_id", "code"),
    UniqueConstraint("template_id", "stage_code"),
    UniqueConstraint("template_id", "sequence"),
    CheckConstraint("sequence >= 1", name="sequence"),
)

# Which requirement a review stage's correction request reopens. One row per review stage
# of a template version, so a correction always maps to exactly one requirement.
requirement_corrections = Table(
    "requirement_corrections",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("template_id", Uuid(), ForeignKey("workflow_templates.id"), nullable=False),
    Column("review_stage_code", String(40), nullable=False),
    Column("correction_action", String(60), nullable=False),
    Column("requirement_id", Uuid(), ForeignKey("submission_requirements.id"), nullable=False),
    UniqueConstraint("template_id", "review_stage_code"),
    UniqueConstraint("template_id", "correction_action"),
)

# One governed delivery per ResearchWork and requirement. The worker and the backfill both
# create them; the unique constraint keeps retries and races to one row.
submissions = Table(
    "submissions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column(
        "requirement_definition_id",
        Uuid(),
        ForeignKey("submission_requirements.id"),
        nullable=False,
    ),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("research_work_id", "requirement_definition_id"),
)

# What a ResearchWork produces. Internal records with the work's visibility; they never
# become public except through the governed publication workflow.
research_outputs = Table(
    "research_outputs",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("output_type", String(20), nullable=False),
    Column("title", String(300), nullable=False),
    Column("description", Text()),
    Column("created_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("created_by", "idempotency_key"),
    CheckConstraint(f"output_type IN {OUTPUT_TYPES!r}", name="output_type"),
    CheckConstraint("length(title) BETWEEN 1 AND 300", name="title"),
    CheckConstraint(
        "description IS NULL OR length(description) BETWEEN 1 AND 2000", name="description"
    ),
    # A Master's thesis is one output; corrections become submission versions.
    Index(
        "uq_research_outputs_thesis",
        "research_work_id",
        unique=True,
        postgresql_where=text("output_type = 'THESIS'"),
        sqlite_where=text("output_type = 'THESIS'"),
    ),
)

# RM-031: immutable versions of a submission's file, as approved on issue #23.
SCAN_STATUSES = ("PENDING_SCAN", "CLEAN", "INFECTED")

# One accepted upload. Every column is evidence: a trigger forbids updates and deletes.
# The file itself lives in storage under ``storage_id``, never under its original name.
submission_versions = Table(
    "submission_versions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("submission_id", Uuid(), ForeignKey("submissions.id"), nullable=False),
    Column("version_number", Integer(), nullable=False),
    Column("storage_id", String(32), nullable=False, unique=True),
    Column("original_filename", String(255), nullable=False),
    Column("media_type", String(100), nullable=False),
    Column("size_bytes", BigInteger(), nullable=False),
    Column("sha256", String(64), nullable=False),
    Column("uploaded_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("uploaded_at", _TIMESTAMP, nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    UniqueConstraint("submission_id", "version_number"),
    # The same content is never accepted twice for one requirement.
    UniqueConstraint("submission_id", "sha256"),
    UniqueConstraint("uploaded_by", "idempotency_key"),
    CheckConstraint("version_number >= 1", name="version_number"),
    CheckConstraint("size_bytes > 0", name="size_bytes"),
    CheckConstraint("length(sha256) = 64", name="sha256"),
    CheckConstraint("length(storage_id) = 32", name="storage_id"),
    Index("ix_submission_versions_uploader_time", "uploaded_by", "uploaded_at"),
)

# A version's malware scan. It starts ``PENDING_SCAN`` and a trigger lets it change once,
# to ``CLEAN`` or ``INFECTED``; only a clean version is served, submitted or processed.
submission_version_scans = Table(
    "submission_version_scans",
    metadata,
    Column(
        "submission_version_id",
        Uuid(),
        ForeignKey("submission_versions.id"),
        primary_key=True,
    ),
    Column("status", String(20), nullable=False),
    Column("scanner", String(40)),
    Column("scanner_version", String(200)),
    Column("finding", String(200)),
    Column("scanned_at", _TIMESTAMP),
    CheckConstraint(f"status IN {SCAN_STATUSES!r}", name="status"),
    CheckConstraint(
        "(status = 'PENDING_SCAN' AND scanned_at IS NULL)"
        " OR (status <> 'PENDING_SCAN' AND scanned_at IS NOT NULL AND scanner IS NOT NULL)",
        name="result",
    ),
)

# The exact version a submission transition submitted, bound in the same transaction as
# the transition. One per workflow revision; immutable.
submission_bindings = Table(
    "submission_bindings",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("submission_id", Uuid(), ForeignKey("submissions.id"), nullable=False),
    Column("submission_version_id", Uuid(), ForeignKey("submission_versions.id"), nullable=False),
    Column("workflow_revision", Integer(), nullable=False),
    Column("action", String(60), nullable=False),
    Column("bound_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("bound_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("research_work_id", "workflow_revision"),
)


# RM-032: each attempt is a new immutable provenance record. The initial event creates
# one row per version; user retries link to the terminal run they retry.
PROCESSING_STATUSES = ("QUEUED", "PROCESSING", "COMPLETE", "PARTIAL", "FAILED")
document_processing_runs = Table(
    "document_processing_runs",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column(
        "submission_version_id",
        Uuid(),
        ForeignKey("submission_versions.id"),
        nullable=False,
    ),
    Column("retry_of_run_id", Uuid(), ForeignKey("document_processing_runs.id")),
    Column("job_id", Uuid(), ForeignKey("background_jobs.id"), unique=True),
    Column("requested_by", Uuid(), ForeignKey("users.id")),
    Column("idempotency_key", String(100)),
    Column("status", String(20), nullable=False),
    Column("source_sha256", String(64), nullable=False),
    Column("processor_name", String(100)),
    Column("processor_version", String(100)),
    Column("configuration", _JSON, nullable=False),
    Column("configuration_sha256", String(64), nullable=False),
    Column("warnings", _JSON, nullable=False),
    Column("failure_code", String(100)),
    Column("failure_retryable", Boolean(), nullable=False),
    Column("text_sha256", String(64)),
    Column("page_count", Integer()),
    Column("character_count", Integer()),
    Column("section_count", Integer()),
    Column("reference_count", Integer()),
    Column("chunk_count", Integer()),
    Column("active_for_retrieval", Boolean(), nullable=False),
    Column("queued_at", _TIMESTAMP, nullable=False),
    Column("started_at", _TIMESTAMP),
    Column("completed_at", _TIMESTAMP),
    CheckConstraint(f"status IN {PROCESSING_STATUSES!r}", name="status"),
    CheckConstraint("length(source_sha256) = 64", name="source_sha256"),
    CheckConstraint("length(configuration_sha256) = 64", name="configuration_sha256"),
    CheckConstraint(
        "(retry_of_run_id IS NULL AND requested_by IS NULL AND idempotency_key IS NULL) OR "
        "(retry_of_run_id IS NOT NULL AND requested_by IS NOT NULL "
        "AND idempotency_key IS NOT NULL)",
        name="retry_request",
    ),
    CheckConstraint(
        "(status IN ('QUEUED', 'PROCESSING') AND completed_at IS NULL) OR "
        "(status IN ('COMPLETE', 'PARTIAL', 'FAILED') AND completed_at IS NOT NULL)",
        name="terminal_time",
    ),
    CheckConstraint(
        "(status = 'COMPLETE') = active_for_retrieval",
        name="active_complete",
    ),
    CheckConstraint(
        "status <> 'FAILED' OR failure_code IS NOT NULL",
        name="failed_reason",
    ),
    CheckConstraint(
        "status NOT IN ('COMPLETE', 'PARTIAL') OR "
        "(text_sha256 IS NOT NULL AND character_count IS NOT NULL AND chunk_count IS NOT NULL)",
        name="artifact_summary",
    ),
    Index(
        "uq_document_processing_initial_run",
        "submission_version_id",
        unique=True,
        postgresql_where=text("retry_of_run_id IS NULL"),
        sqlite_where=text("retry_of_run_id IS NULL"),
    ),
    Index(
        "uq_document_processing_retry_key",
        "requested_by",
        "idempotency_key",
        unique=True,
        postgresql_where=text("requested_by IS NOT NULL"),
        sqlite_where=text("requested_by IS NOT NULL"),
    ),
    Index("ix_document_processing_version_time", "submission_version_id", "queued_at"),
)

document_processing_texts = Table(
    "document_processing_texts",
    metadata,
    Column(
        "processing_run_id",
        Uuid(),
        ForeignKey("document_processing_runs.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("normalized_text", Text(), nullable=False),
)

extracted_sections = Table(
    "extracted_sections",
    metadata,
    Column(
        "processing_run_id",
        Uuid(),
        ForeignKey("document_processing_runs.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("ordinal", Integer(), primary_key=True),
    Column("title", String(300), nullable=False),
    Column("page_number", Integer()),
    Column("start_offset", Integer(), nullable=False),
    Column("end_offset", Integer(), nullable=False),
    Column("validation_state", String(20), nullable=False),
    CheckConstraint("ordinal >= 1", name="ordinal"),
    CheckConstraint("start_offset >= 0 AND end_offset > start_offset", name="span"),
    CheckConstraint("page_number IS NULL OR page_number >= 1", name="page"),
    CheckConstraint("validation_state = 'UNVERIFIED'", name="validation_state"),
)

extracted_references = Table(
    "extracted_references",
    metadata,
    Column(
        "processing_run_id",
        Uuid(),
        ForeignKey("document_processing_runs.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("ordinal", Integer(), primary_key=True),
    Column("reference_text", Text(), nullable=False),
    Column("page_number", Integer()),
    Column("start_offset", Integer(), nullable=False),
    Column("end_offset", Integer(), nullable=False),
    Column("validation_state", String(20), nullable=False),
    CheckConstraint("ordinal >= 1", name="ordinal"),
    CheckConstraint("start_offset >= 0 AND end_offset > start_offset", name="span"),
    CheckConstraint("page_number IS NULL OR page_number >= 1", name="page"),
    CheckConstraint("validation_state = 'UNVERIFIED'", name="validation_state"),
)


# RM-033 (issue #25): metadata candidates extracted from COMPLETE processing runs and the
# human decisions that turn them into validated submission metadata.
METADATA_FIELDS = ("TITLE", "ABSTRACT", "KEYWORDS")
EXTRACTION_OUTCOMES = ("FOUND", "NOT_FOUND")
CANDIDATE_CONFIDENCES = ("LABELED", "POSITIONAL", "NOT_APPLICABLE")
METADATA_DECISIONS = ("ACCEPT", "CORRECT", "REJECT")
# None is stored as SQL NULL, so the checks below can tell "no list" from a list.
_JSON_OR_NULL = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")

# One extraction result per processing run and field. Immutable: a candidate is decided
# or superseded by rows in the tables below, never by changing it.
metadata_candidates = Table(
    "metadata_candidates",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column(
        "processing_run_id",
        Uuid(),
        ForeignKey("document_processing_runs.id"),
        nullable=False,
    ),
    Column("submission_version_id", Uuid(), ForeignKey("submission_versions.id"), nullable=False),
    Column("submission_id", Uuid(), ForeignKey("submissions.id"), nullable=False),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("field", String(20), nullable=False),
    Column("outcome", String(20), nullable=False),
    Column("confidence", String(20), nullable=False),
    # The extracted representation exactly as found in the run's normalized text.
    Column("extracted_value", Text()),
    # Keywords only: the extracted list, trimmed and without case-insensitive repeats.
    Column("normalized_keywords", _JSON_OR_NULL),
    Column("page_number", Integer()),
    Column("start_offset", Integer()),
    Column("end_offset", Integer()),
    Column("extractor_name", String(100), nullable=False),
    Column("extractor_version", String(100), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("processing_run_id", "field"),
    CheckConstraint(f"field IN {METADATA_FIELDS!r}", name="field"),
    CheckConstraint(f"outcome IN {EXTRACTION_OUTCOMES!r}", name="outcome"),
    CheckConstraint(f"confidence IN {CANDIDATE_CONFIDENCES!r}", name="confidence"),
    CheckConstraint(
        "(outcome = 'FOUND' AND confidence <> 'NOT_APPLICABLE' AND extracted_value IS NOT NULL"
        " AND start_offset IS NOT NULL AND end_offset IS NOT NULL)"
        " OR (outcome = 'NOT_FOUND' AND confidence = 'NOT_APPLICABLE'"
        " AND extracted_value IS NULL AND start_offset IS NULL AND end_offset IS NULL"
        " AND page_number IS NULL)",
        name="outcome_evidence",
    ),
    CheckConstraint(
        "start_offset IS NULL OR (start_offset >= 0 AND end_offset > start_offset)",
        name="span",
    ),
    CheckConstraint("page_number IS NULL OR page_number >= 1", name="page"),
    CheckConstraint(
        "(field = 'KEYWORDS' AND outcome = 'FOUND') = (normalized_keywords IS NOT NULL)",
        name="keywords",
    ),
    Index("ix_metadata_candidates_submission_field", "submission_id", "field"),
)

# A pending candidate replaced by a newer extraction. Immutable.
metadata_candidate_supersessions = Table(
    "metadata_candidate_supersessions",
    metadata,
    Column("candidate_id", Uuid(), ForeignKey("metadata_candidates.id"), primary_key=True),
    Column(
        "superseded_by_candidate_id",
        Uuid(),
        ForeignKey("metadata_candidates.id"),
        nullable=False,
    ),
    Column("superseded_at", _TIMESTAMP, nullable=False),
    CheckConstraint("candidate_id <> superseded_by_candidate_id", name="distinct"),
)

# The one human decision on a candidate. Immutable.
metadata_decisions = Table(
    "metadata_decisions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column(
        "candidate_id",
        Uuid(),
        ForeignKey("metadata_candidates.id"),
        nullable=False,
        unique=True,
    ),
    Column("decision", String(20), nullable=False),
    Column("corrected_value", Text()),
    Column("corrected_keywords", _JSON_OR_NULL),
    Column("rationale", Text()),
    Column("decided_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("decided_as", String(50)),
    Column("decided_at", _TIMESTAMP, nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    UniqueConstraint("decided_by", "idempotency_key"),
    CheckConstraint(f"decision IN {METADATA_DECISIONS!r}", name="decision"),
    CheckConstraint(
        "decision <> 'REJECT' OR (rationale IS NOT NULL AND length(rationale) BETWEEN 10 AND 2000)",
        name="rejection",
    ),
    CheckConstraint(
        "decision = 'CORRECT' OR (corrected_value IS NULL AND corrected_keywords IS NULL)",
        name="correction",
    ),
    CheckConstraint(
        "decision <> 'CORRECT' OR corrected_value IS NOT NULL OR corrected_keywords IS NOT NULL",
        name="corrected",
    ),
)

# ValidatedSubmissionMetadata: the authoritative value of one field of one submission,
# append-only. The latest revision is current; every earlier one stays as history.
validated_submission_metadata = Table(
    "validated_submission_metadata",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("submission_id", Uuid(), ForeignKey("submissions.id"), nullable=False),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("field", String(20), nullable=False),
    Column("revision", Integer(), nullable=False),
    Column("value", Text()),
    Column("normalized_keywords", _JSON_OR_NULL),
    Column("source_candidate_id", Uuid(), ForeignKey("metadata_candidates.id"), nullable=False),
    Column(
        "decision_id",
        Uuid(),
        ForeignKey("metadata_decisions.id"),
        nullable=False,
        unique=True,
    ),
    Column("validated_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("validated_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("submission_id", "field", "revision"),
    CheckConstraint(f"field IN {METADATA_FIELDS!r}", name="field"),
    CheckConstraint("revision >= 1", name="revision"),
    CheckConstraint(
        "(field = 'KEYWORDS' AND normalized_keywords IS NOT NULL AND value IS NULL)"
        " OR (field <> 'KEYWORDS' AND value IS NOT NULL AND normalized_keywords IS NULL)",
        name="value_shape",
    ),
)
