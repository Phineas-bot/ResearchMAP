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
_JSON = JSON().with_variant(JSONB(), "postgresql")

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

# One immutable case per exact submission binding. Status is derived from its append-only
# decisions, so the case and its source/assignment provenance are never updated.
submission_review_cases = Table(
    "submission_review_cases",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column(
        "submission_binding_id",
        Uuid(),
        ForeignKey("submission_bindings.id"),
        nullable=False,
    ),
    Column("submission_version_id", Uuid(), ForeignKey("submission_versions.id"), nullable=False),
    Column("submission_id", Uuid(), ForeignKey("submissions.id"), nullable=False),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("workflow_instance_id", Uuid(), ForeignKey("workflow_instances.id"), nullable=False),
    Column("workflow_revision", Integer(), nullable=False),
    Column("workflow_stage", String(60), nullable=False),
    Column("responsible_role", String(40), nullable=False),
    Column("initial_assignment_id", Uuid(), ForeignKey("work_assignments.id")),
    Column("initial_reviewer_user_id", Uuid(), ForeignKey("users.id")),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("submission_binding_id", "workflow_revision"),
    CheckConstraint("workflow_revision >= 1", name="workflow_revision"),
    CheckConstraint(
        "responsible_role IN ('supervisor', 'examiner', 'faculty_administrator')",
        name="responsible_role",
    ),
    CheckConstraint(
        "(initial_assignment_id IS NULL) = (initial_reviewer_user_id IS NULL)",
        name="initial_assignment",
    ),
)

# Decisions are append-only. An escalation is sequence 1; its faculty resolution is
# sequence 2. An approve/correction decision records the exact workflow transition.
submission_review_decisions = Table(
    "submission_review_decisions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("review_case_id", Uuid(), ForeignKey("submission_review_cases.id"), nullable=False),
    Column("sequence", Integer(), nullable=False),
    Column("outcome", String(30), nullable=False),
    Column("rationale", Text(), nullable=False),
    Column("actor_user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("actor_role", String(50), nullable=False),
    Column("authorized_assignment_id", Uuid(), ForeignKey("work_assignments.id")),
    Column("workflow_transition", String(60)),
    Column("workflow_revision_before", Integer(), nullable=False),
    Column("workflow_revision_after", Integer()),
    Column("evidence_snapshot", _JSON, nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    Column("decided_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("review_case_id", "sequence"),
    UniqueConstraint("actor_user_id", "idempotency_key"),
    CheckConstraint("sequence IN (1, 2)", name="sequence"),
    CheckConstraint("outcome IN ('APPROVE', 'REQUEST_CORRECTIONS', 'ESCALATE')", name="outcome"),
    CheckConstraint("length(rationale) BETWEEN 10 AND 2000", name="rationale"),
    CheckConstraint(
        "(outcome = 'ESCALATE' AND workflow_transition IS NULL "
        "AND workflow_revision_after IS NULL) OR "
        "(outcome <> 'ESCALATE' AND workflow_transition IS NOT NULL "
        "AND workflow_revision_after IS NOT NULL)",
        name="workflow_result",
    ),
)
