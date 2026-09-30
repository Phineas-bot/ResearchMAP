from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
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

RESEARCH_TYPES = ("BSC_PROJECT", "MASTERS_THESIS", "FACULTY_RESEARCH")
RULE_OUTCOMES = ("PASS", "FAIL", "NOT_EVALUATED")
RUN_STATUSES = ("QUEUED", "PROCESSING", "COMPLETE", "FAILED", "NO_APPLICABLE_STANDARD")

standard_profiles = Table(
    "standard_profiles",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("faculty_id", Uuid(), ForeignKey("faculties.id"), nullable=False),
    Column("research_type", String(30), nullable=False),
    Column("submission_requirement_code", String(40), nullable=False),
    Column("created_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("faculty_id", "research_type", "submission_requirement_code"),
    CheckConstraint(f"research_type IN {RESEARCH_TYPES!r}", name="research_type"),
    CheckConstraint(
        "length(submission_requirement_code) BETWEEN 1 AND 40",
        name="requirement_code",
    ),
)

standard_versions = Table(
    "standard_versions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("profile_id", Uuid(), ForeignKey("standard_profiles.id"), nullable=False),
    Column("version_number", Integer(), nullable=False),
    Column("status", String(20), nullable=False),
    Column("rules_schema_version", Integer(), nullable=False),
    Column("rules", _JSON, nullable=False),
    Column("created_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("updated_at", _TIMESTAMP, nullable=False),
    Column("validated_by", Uuid(), ForeignKey("users.id")),
    Column("validated_at", _TIMESTAMP),
    UniqueConstraint("profile_id", "version_number"),
    CheckConstraint("version_number >= 1", name="version_number"),
    CheckConstraint("status IN ('DRAFT', 'VALIDATED')", name="status"),
    CheckConstraint("rules_schema_version = 1", name="rules_schema_version"),
    CheckConstraint(
        "(status = 'DRAFT' AND validated_by IS NULL AND validated_at IS NULL) OR "
        "(status = 'VALIDATED' AND validated_by IS NOT NULL AND validated_at IS NOT NULL)",
        name="validation",
    ),
)

standard_activations = Table(
    "standard_activations",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("profile_id", Uuid(), ForeignKey("standard_profiles.id"), nullable=False),
    Column("standard_version_id", Uuid(), ForeignKey("standard_versions.id"), nullable=False),
    Column("effective_at", _TIMESTAMP, nullable=False),
    Column("rationale", Text(), nullable=False),
    Column("activated_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("activated_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("standard_version_id"),
    UniqueConstraint("profile_id", "effective_at"),
    CheckConstraint("length(rationale) BETWEEN 10 AND 2000", name="rationale"),
    Index("ix_standard_activations_effective", "profile_id", "effective_at"),
)

compliance_runs = Table(
    "compliance_runs",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("submission_version_id", Uuid(), ForeignKey("submission_versions.id"), nullable=False),
    Column(
        "processing_run_id",
        Uuid(),
        ForeignKey("document_processing_runs.id"),
        nullable=False,
    ),
    Column("standard_version_id", Uuid(), ForeignKey("standard_versions.id")),
    Column("activation_id", Uuid(), ForeignKey("standard_activations.id")),
    Column("retry_of_run_id", Uuid(), ForeignKey("compliance_runs.id")),
    Column("job_id", Uuid(), ForeignKey("background_jobs.id"), unique=True),
    Column("requested_by", Uuid(), ForeignKey("users.id")),
    Column("idempotency_key", String(100)),
    Column("run_kind", String(20), nullable=False),
    Column("binding_time", _TIMESTAMP, nullable=False),
    Column("status", String(30), nullable=False),
    Column("engine_version", String(80), nullable=False),
    Column("input_digest", String(64), nullable=False),
    Column("failure_code", String(80)),
    Column("failure_retryable", Boolean(), nullable=False),
    Column("queued_at", _TIMESTAMP, nullable=False),
    Column("started_at", _TIMESTAMP),
    Column("completed_at", _TIMESTAMP),
    CheckConstraint("run_kind IN ('SUBMITTED', 'PRE_SUBMISSION')", name="run_kind"),
    CheckConstraint(f"status IN {RUN_STATUSES!r}", name="status"),
    CheckConstraint("length(input_digest) = 64", name="input_digest"),
    CheckConstraint(
        "(requested_by IS NULL AND idempotency_key IS NULL) OR "
        "(requested_by IS NOT NULL AND idempotency_key IS NOT NULL)",
        name="request_identity",
    ),
    CheckConstraint(
        "(standard_version_id IS NULL) = (activation_id IS NULL)",
        name="standard_provenance",
    ),
    CheckConstraint(
        "status <> 'NO_APPLICABLE_STANDARD' OR standard_version_id IS NULL",
        name="no_standard",
    ),
    CheckConstraint(
        "(status IN ('QUEUED', 'PROCESSING') AND completed_at IS NULL) OR "
        "(status IN ('COMPLETE', 'FAILED', 'NO_APPLICABLE_STANDARD') "
        "AND completed_at IS NOT NULL)",
        name="terminal_time",
    ),
    CheckConstraint("status <> 'FAILED' OR failure_code IS NOT NULL", name="failed_reason"),
    Index("ix_compliance_runs_version_time", "submission_version_id", "queued_at"),
    Index(
        "uq_compliance_runs_initial_digest",
        "input_digest",
        unique=True,
        postgresql_where=text("retry_of_run_id IS NULL"),
        sqlite_where=text("retry_of_run_id IS NULL"),
    ),
    Index(
        "uq_compliance_runs_retry_of",
        "retry_of_run_id",
        unique=True,
        postgresql_where=text("retry_of_run_id IS NOT NULL"),
        sqlite_where=text("retry_of_run_id IS NOT NULL"),
    ),
    Index(
        "uq_compliance_runs_request_key",
        "requested_by",
        "idempotency_key",
        unique=True,
        postgresql_where=text("requested_by IS NOT NULL"),
        sqlite_where=text("requested_by IS NOT NULL"),
    ),
)

compliance_findings = Table(
    "compliance_findings",
    metadata,
    Column("compliance_run_id", Uuid(), ForeignKey("compliance_runs.id"), primary_key=True),
    Column("ordinal", Integer(), primary_key=True),
    Column("rule_id", String(100), nullable=False),
    Column("rule_type", String(40), nullable=False),
    Column("title", String(200), nullable=False),
    Column("severity", String(20), nullable=False),
    Column("outcome", String(20), nullable=False),
    Column("expected_value", _JSON, nullable=False),
    Column("actual_value", _JSON, nullable=False),
    Column("evidence", _JSON, nullable=False),
    Column("advisory_evidence", Boolean(), nullable=False),
    CheckConstraint("ordinal >= 1", name="ordinal"),
    CheckConstraint(f"outcome IN {RULE_OUTCOMES!r}", name="outcome"),
    CheckConstraint("severity IN ('INFO', 'WARNING', 'ERROR')", name="severity"),
)

# An immutable description of the exact submitted versions considered by one
# similarity run.  The JSON members contain identifiers and checksums only; the
# source text remains in the exact processing projection.
similarity_corpus_versions = Table(
    "similarity_corpus_versions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("faculty_id", Uuid(), ForeignKey("faculties.id"), nullable=False),
    Column("definition", String(80), nullable=False),
    Column("members", _JSON, nullable=False),
    Column("exclusions", _JSON, nullable=False),
    Column("digest", String(64), nullable=False, unique=True),
    Column("created_at", _TIMESTAMP, nullable=False),
    CheckConstraint("length(digest) = 64", name="digest"),
)

similarity_reports = Table(
    "similarity_reports",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("submission_version_id", Uuid(), ForeignKey("submission_versions.id"), nullable=False),
    Column("processing_run_id", Uuid(), ForeignKey("document_processing_runs.id"), nullable=False),
    Column(
        "corpus_version_id", Uuid(), ForeignKey("similarity_corpus_versions.id"), nullable=False
    ),
    Column("index_version_id", Uuid(), ForeignKey("knowledge_index_versions.id")),
    Column("rerun_of_report_id", Uuid(), ForeignKey("similarity_reports.id")),
    Column("job_id", Uuid(), ForeignKey("background_jobs.id"), unique=True),
    Column("requested_by", Uuid(), ForeignKey("users.id")),
    Column("idempotency_key", String(100)),
    Column("status", String(20), nullable=False),
    Column("algorithm_version", String(80), nullable=False),
    Column("configuration", _JSON, nullable=False),
    Column("configuration_digest", String(64), nullable=False),
    Column("input_digest", String(64), nullable=False),
    Column("failure_code", String(80)),
    Column("failure_retryable", Boolean(), nullable=False),
    Column("queued_at", _TIMESTAMP, nullable=False),
    Column("started_at", _TIMESTAMP),
    Column("completed_at", _TIMESTAMP),
    CheckConstraint("status IN ('QUEUED', 'PROCESSING', 'COMPLETE', 'FAILED')", name="status"),
    CheckConstraint("length(configuration_digest) = 64", name="configuration_digest"),
    CheckConstraint("length(input_digest) = 64", name="input_digest"),
    CheckConstraint(
        "(requested_by IS NULL AND idempotency_key IS NULL) OR "
        "(requested_by IS NOT NULL AND idempotency_key IS NOT NULL)",
        name="request_identity",
    ),
    CheckConstraint(
        "(status IN ('QUEUED', 'PROCESSING') AND completed_at IS NULL) OR "
        "(status IN ('COMPLETE', 'FAILED') AND completed_at IS NOT NULL)",
        name="terminal_time",
    ),
    CheckConstraint("status <> 'FAILED' OR failure_code IS NOT NULL", name="failed_reason"),
    Index("ix_similarity_reports_version_time", "submission_version_id", "queued_at"),
    Index(
        "uq_similarity_reports_initial",
        "submission_version_id",
        unique=True,
        postgresql_where=text("rerun_of_report_id IS NULL"),
        sqlite_where=text("rerun_of_report_id IS NULL"),
    ),
    Index(
        "uq_similarity_reports_request_key",
        "requested_by",
        "idempotency_key",
        unique=True,
        postgresql_where=text("requested_by IS NOT NULL"),
        sqlite_where=text("requested_by IS NOT NULL"),
    ),
)

similarity_matches = Table(
    "similarity_matches",
    metadata,
    Column("report_id", Uuid(), ForeignKey("similarity_reports.id"), primary_key=True),
    Column("ordinal", Integer(), primary_key=True),
    Column("target_chunk_id", Uuid(), ForeignKey("document_chunks.id"), nullable=False),
    Column("source_chunk_id", Uuid(), ForeignKey("document_chunks.id"), nullable=False),
    Column(
        "source_submission_version_id", Uuid(), ForeignKey("submission_versions.id"), nullable=False
    ),
    Column(
        "source_processing_run_id",
        Uuid(),
        ForeignKey("document_processing_runs.id"),
        nullable=False,
    ),
    Column("score", Float(), nullable=False),
    Column("target_text_sha256", String(64), nullable=False),
    Column("source_text_sha256", String(64), nullable=False),
    Column("target_coordinates", _JSON, nullable=False),
    Column("source_coordinates", _JSON, nullable=False),
    Column("target_excerpt", Text(), nullable=False),
    Column("source_excerpt", Text(), nullable=False),
    CheckConstraint("ordinal BETWEEN 1 AND 20", name="ordinal"),
    CheckConstraint("score BETWEEN -1 AND 1", name="score"),
    UniqueConstraint("report_id", "target_chunk_id", "source_chunk_id"),
)

__all__ = [
    "compliance_findings",
    "compliance_runs",
    "standard_activations",
    "standard_profiles",
    "standard_versions",
    "similarity_corpus_versions",
    "similarity_matches",
    "similarity_reports",
]
