from sqlalchemy import (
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
