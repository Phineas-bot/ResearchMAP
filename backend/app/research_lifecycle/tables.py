from sqlalchemy import (
    JSON,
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
)
from sqlalchemy.dialects.postgresql import JSONB

from app.system.database import metadata

_TIMESTAMP = DateTime(timezone=True)

PROPOSAL_STATUSES = "('draft', 'submitted', 'revision_requested', 'approved', 'rejected')"
# A draft has never been submitted; every later state keeps its latest submission.
SUBMISSION_STATE = (
    "(status = 'draft' AND submitted_at IS NULL AND submitted_version_id IS NULL"
    " AND submitted_by IS NULL)"
    " OR (status IN ('submitted', 'revision_requested', 'approved', 'rejected')"
    " AND submitted_at IS NOT NULL"
    " AND submitted_version_id IS NOT NULL AND submitted_by IS NOT NULL)"
)
# Only the final outcomes carry a decision time.
DECISION_STATE = "(status IN ('approved', 'rejected')) = (decided_at IS NOT NULL)"
RESEARCH_TYPE_CHECK = "research_type IN ('BSC_PROJECT', 'MASTERS_THESIS', 'FACULTY_RESEARCH')"

research_proposals = Table(
    "research_proposals",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("owner_user_id", Uuid(), ForeignKey("users.id"), nullable=False, index=True),
    Column("department_id", Uuid(), ForeignKey("departments.id"), nullable=False, index=True),
    Column("research_type", String(30), nullable=False),
    Column("status", String(30), nullable=False),
    # Mutable head: the title and pointer of the latest immutable revision.
    Column("title", String(300), nullable=False),
    Column(
        "current_version_id",
        Uuid(),
        ForeignKey(
            "proposal_versions.id",
            use_alter=True,
            name="fk_research_proposals_current_version_id_proposal_versions",
        ),
    ),
    Column("current_version_number", Integer(), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("updated_at", _TIMESTAMP, nullable=False),
    Column("submitted_at", _TIMESTAMP),
    # The exact revision under review and who submitted it.
    Column(
        "submitted_version_id",
        Uuid(),
        ForeignKey(
            "proposal_versions.id",
            use_alter=True,
            name="fk_research_proposals_submitted_version_id_proposal_versions",
        ),
    ),
    Column("submitted_by", Uuid(), ForeignKey("users.id")),
    Column("decided_at", _TIMESTAMP),
    CheckConstraint(RESEARCH_TYPE_CHECK, name="research_type"),
    CheckConstraint(f"status IN {PROPOSAL_STATUSES}", name="status"),
    CheckConstraint(SUBMISSION_STATE, name="submission"),
    CheckConstraint(DECISION_STATE, name="decision"),
    CheckConstraint("current_version_number >= 1", name="current_version_number"),
    Index("ix_research_proposals_queue", "department_id", "status", "submitted_at"),
)

# Append-only: the migration installs a PostgreSQL trigger rejecting UPDATE/DELETE.
proposal_versions = Table(
    "proposal_versions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("proposal_id", Uuid(), ForeignKey("research_proposals.id"), nullable=False),
    Column("version_number", Integer(), nullable=False),
    Column("title", String(300), nullable=False),
    Column("abstract", Text(), nullable=False),
    Column("keywords", JSON().with_variant(JSONB(), "postgresql"), nullable=False),
    Column("methodology_summary", Text(), nullable=False),
    Column("created_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("proposal_id", "version_number"),
    CheckConstraint("version_number >= 1", name="version_number"),
)

# The canonical research record (ADR-010). Approval creates exactly one per proposal,
# from the exact approved revision. The proposal, revision and decision it came from
# never change: a PostgreSQL trigger rejects such updates and every delete.
# ``decision_id`` names the review_supervision decision without a foreign key, so this
# module's schema does not depend on the module that orchestrates it.
research_works = Table(
    "research_works",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("proposal_id", Uuid(), ForeignKey("research_proposals.id"), nullable=False),
    Column("proposal_version_id", Uuid(), ForeignKey("proposal_versions.id"), nullable=False),
    Column("decision_id", Uuid(), nullable=False),
    Column("owner_user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("department_id", Uuid(), ForeignKey("departments.id"), nullable=False),
    Column("research_type", String(30), nullable=False),
    Column("title", String(300), nullable=False),
    Column("status", String(20), nullable=False),
    Column("created_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("proposal_id"),
    UniqueConstraint("decision_id"),
    CheckConstraint(RESEARCH_TYPE_CHECK, name="research_type"),
    CheckConstraint("status IN ('active', 'completed', 'archived')", name="status"),
)
