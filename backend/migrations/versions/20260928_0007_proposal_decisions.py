"""Record proposal decisions and create ResearchWorks on approval.

Revision ID: 20260928_0007
Revises: 20260927_0006
Create Date: 2026-09-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260928_0007"
down_revision: str | None = "20260927_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUS_CHECK = "ck_research_proposals_status"
SUBMISSION_CHECK = "ck_research_proposals_submission"
DECISION_CHECK = "ck_research_proposals_decision"
STATUSES = "status IN ('draft', 'submitted', 'revision_requested', 'approved', 'rejected')"
SUBMISSION_STATE = (
    "(status = 'draft' AND submitted_at IS NULL AND submitted_version_id IS NULL"
    " AND submitted_by IS NULL)"
    " OR (status IN ('submitted', 'revision_requested', 'approved', 'rejected')"
    " AND submitted_at IS NOT NULL"
    " AND submitted_version_id IS NOT NULL AND submitted_by IS NOT NULL)"
)
DECISION_STATE = "(status IN ('approved', 'rejected')) = (decided_at IS NOT NULL)"
PREVIOUS_SUBMISSION_STATE = (
    "(status = 'draft' AND submitted_at IS NULL AND submitted_version_id IS NULL"
    " AND submitted_by IS NULL)"
    " OR (status = 'submitted' AND submitted_at IS NOT NULL"
    " AND submitted_version_id IS NOT NULL AND submitted_by IS NOT NULL)"
)
RESEARCH_TYPES = "research_type IN ('BSC_PROJECT', 'MASTERS_THESIS', 'FACULTY_RESEARCH')"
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


def upgrade() -> None:
    is_postgres = op.get_bind().dialect.name == "postgresql"
    if is_postgres:
        op.drop_constraint(op.f(SUBMISSION_CHECK), "research_proposals", type_="check")
        op.drop_constraint(op.f(STATUS_CHECK), "research_proposals", type_="check")
        op.create_check_constraint(op.f(STATUS_CHECK), "research_proposals", STATUSES)
        op.create_check_constraint(op.f(SUBMISSION_CHECK), "research_proposals", SUBMISSION_STATE)
        op.create_check_constraint(op.f(DECISION_CHECK), "research_proposals", DECISION_STATE)

    op.create_table(
        "proposal_decisions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("proposal_id", sa.Uuid(), sa.ForeignKey("research_proposals.id"), nullable=False),
        sa.Column(
            "proposal_version_id", sa.Uuid(), sa.ForeignKey("proposal_versions.id"), nullable=False
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("rationale", sa.Text()),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("actor_role", sa.String(50), nullable=False),
        sa.Column("department_id", sa.Uuid(), sa.ForeignKey("departments.id"), nullable=False),
        sa.Column("faculty_id", sa.Uuid(), sa.ForeignKey("faculties.id"), nullable=False),
        sa.Column("previous_status", sa.String(30), nullable=False),
        sa.Column("next_status", sa.String(30), nullable=False),
        sa.Column("policy_version", sa.String(80), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("proposal_version_id"),
        sa.CheckConstraint(
            "decision IN ('approve', 'request_revision', 'reject')", name="decision"
        ),
        sa.CheckConstraint(RATIONALE_RULE, name="rationale"),
        sa.CheckConstraint(TRANSITION_RULE, name="transition"),
    )
    op.create_table(
        "research_works",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("proposal_id", sa.Uuid(), sa.ForeignKey("research_proposals.id"), nullable=False),
        sa.Column(
            "proposal_version_id", sa.Uuid(), sa.ForeignKey("proposal_versions.id"), nullable=False
        ),
        sa.Column("decision_id", sa.Uuid(), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("department_id", sa.Uuid(), sa.ForeignKey("departments.id"), nullable=False),
        sa.Column("research_type", sa.String(30), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("proposal_id"),
        sa.UniqueConstraint("decision_id"),
        sa.CheckConstraint(RESEARCH_TYPES, name="research_type"),
        sa.CheckConstraint("status IN ('active', 'completed', 'archived')", name="status"),
    )
    if is_postgres:
        # Decisions are academic records: never changed or deleted.
        op.execute(
            """
            CREATE FUNCTION proposal_decisions_immutable() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'proposal_decisions is append-only';
            END;
            $$
            """
        )
        op.execute(
            """
            CREATE TRIGGER proposal_decisions_immutable
            BEFORE UPDATE OR DELETE ON proposal_decisions
            FOR EACH ROW EXECUTE FUNCTION proposal_decisions_immutable()
            """
        )
        # A ResearchWork may change state later, but never where it came from.
        op.execute(
            """
            CREATE FUNCTION research_works_keep_provenance() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                IF TG_OP = 'DELETE' THEN
                    RAISE EXCEPTION 'research_works rows are never deleted';
                END IF;
                IF NEW.proposal_id IS DISTINCT FROM OLD.proposal_id
                    OR NEW.proposal_version_id IS DISTINCT FROM OLD.proposal_version_id
                    OR NEW.decision_id IS DISTINCT FROM OLD.decision_id
                    OR NEW.created_by IS DISTINCT FROM OLD.created_by
                    OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
                    RAISE EXCEPTION 'research_works provenance is immutable';
                END IF;
                RETURN NEW;
            END;
            $$
            """
        )
        op.execute(
            """
            CREATE TRIGGER research_works_keep_provenance
            BEFORE UPDATE OR DELETE ON research_works
            FOR EACH ROW EXECUTE FUNCTION research_works_keep_provenance()
            """
        )


def downgrade() -> None:
    is_postgres = op.get_bind().dialect.name == "postgresql"
    if is_postgres:
        op.execute("DROP TRIGGER research_works_keep_provenance ON research_works")
        op.execute("DROP FUNCTION research_works_keep_provenance()")
        op.execute("DROP TRIGGER proposal_decisions_immutable ON proposal_decisions")
        op.execute("DROP FUNCTION proposal_decisions_immutable()")
    op.drop_table("research_works")
    op.drop_table("proposal_decisions")
    if is_postgres:
        op.drop_constraint(op.f(DECISION_CHECK), "research_proposals", type_="check")
        op.drop_constraint(op.f(SUBMISSION_CHECK), "research_proposals", type_="check")
        op.drop_constraint(op.f(STATUS_CHECK), "research_proposals", type_="check")
        # Restoring the earlier rules fails while decided proposals exist, so a downgrade
        # never silently turns decisions back into submissions.
        op.create_check_constraint(
            op.f(STATUS_CHECK), "research_proposals", "status IN ('draft', 'submitted')"
        )
        op.create_check_constraint(
            op.f(SUBMISSION_CHECK), "research_proposals", PREVIOUS_SUBMISSION_STATE
        )
