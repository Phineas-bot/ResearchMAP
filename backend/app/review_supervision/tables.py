from sqlalchemy import (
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

from app.system.database import metadata

_TIMESTAMP = DateTime(timezone=True)

# Rejection and revision requests explain themselves; an approval note is optional.
RATIONALE_RULE = (
    "(decision = 'approve' AND (rationale IS NULL OR length(rationale) BETWEEN 1 AND 2000))"
    " OR (decision IN ('request_revision', 'reject') AND rationale IS NOT NULL"
    " AND length(rationale) BETWEEN 10 AND 2000)"
)
TRANSITION_RULE = (
    "previous_status = 'submitted' AND ("
    "(decision = 'approve' AND next_status = 'approved')"
    " OR (decision = 'request_revision' AND next_status = 'revision_requested')"
    " OR (decision = 'reject' AND next_status = 'rejected'))"
)

# An authorized academic decision on one exact submitted revision. Each submitted
# revision receives exactly one outcome, and a PostgreSQL trigger keeps rows immutable.
proposal_decisions = Table(
    "proposal_decisions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("proposal_id", Uuid(), ForeignKey("research_proposals.id"), nullable=False),
    Column("proposal_version_id", Uuid(), ForeignKey("proposal_versions.id"), nullable=False),
    Column("version_number", Integer(), nullable=False),
    Column("decision", String(20), nullable=False),
    Column("rationale", Text()),
    Column("actor_user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("actor_role", String(50), nullable=False),
    Column("department_id", Uuid(), ForeignKey("departments.id"), nullable=False),
    Column("faculty_id", Uuid(), ForeignKey("faculties.id"), nullable=False),
    Column("previous_status", String(30), nullable=False),
    Column("next_status", String(30), nullable=False),
    Column("policy_version", String(80), nullable=False),
    Column("decided_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("proposal_version_id"),
    CheckConstraint("decision IN ('approve', 'request_revision', 'reject')", name="decision"),
    CheckConstraint(RATIONALE_RULE, name="rationale"),
    CheckConstraint(TRANSITION_RULE, name="transition"),
)
