from sqlalchemy import (
    BigInteger,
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

from app.system.database import metadata

_TIMESTAMP = DateTime(timezone=True)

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
