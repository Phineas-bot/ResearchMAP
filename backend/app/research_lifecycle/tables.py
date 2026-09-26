from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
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
    Column("decided_at", _TIMESTAMP),
    CheckConstraint(
        "research_type IN ('BSC_PROJECT', 'MASTERS_THESIS', 'FACULTY_RESEARCH')",
        name="research_type",
    ),
    CheckConstraint("status IN ('draft')", name="status"),
    CheckConstraint("current_version_number >= 1", name="current_version_number"),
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
