"""Exact-version academic review cases and append-only decisions.

Revision ID: 20261007_0016
Revises: 20261006_0015
"""

import os

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261007_0016"
down_revision = "20261006_0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "submission_review_cases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("submission_binding_id", sa.Uuid(), nullable=False),
        sa.Column("submission_version_id", sa.Uuid(), nullable=False),
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("research_work_id", sa.Uuid(), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=False),
        sa.Column("workflow_revision", sa.Integer(), nullable=False),
        sa.Column("workflow_stage", sa.String(60), nullable=False),
        sa.Column("responsible_role", sa.String(40), nullable=False),
        sa.Column("initial_assignment_id", sa.Uuid()),
        sa.Column("initial_reviewer_user_id", sa.Uuid()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(initial_assignment_id IS NULL) = (initial_reviewer_user_id IS NULL)",
            name=op.f("ck_submission_review_cases_initial_assignment"),
        ),
        sa.CheckConstraint(
            "responsible_role IN ('supervisor', 'examiner', 'faculty_administrator')",
            name=op.f("ck_submission_review_cases_responsible_role"),
        ),
        sa.CheckConstraint(
            "workflow_revision >= 1", name=op.f("ck_submission_review_cases_workflow_revision")
        ),
        sa.ForeignKeyConstraint(
            ["initial_assignment_id"],
            ["work_assignments.id"],
            name=op.f("fk_submission_review_cases_initial_assignment_id_work_assignments"),
        ),
        sa.ForeignKeyConstraint(
            ["initial_reviewer_user_id"],
            ["users.id"],
            name=op.f("fk_submission_review_cases_initial_reviewer_user_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["research_work_id"],
            ["research_works.id"],
            name=op.f("fk_submission_review_cases_research_work_id_research_works"),
        ),
        sa.ForeignKeyConstraint(
            ["submission_binding_id"],
            ["submission_bindings.id"],
            name=op.f("fk_submission_review_cases_submission_binding_id_submission_bindings"),
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"],
            ["submissions.id"],
            name=op.f("fk_submission_review_cases_submission_id_submissions"),
        ),
        sa.ForeignKeyConstraint(
            ["submission_version_id"],
            ["submission_versions.id"],
            name=op.f("fk_submission_review_cases_submission_version_id_submission_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["workflow_instance_id"],
            ["workflow_instances.id"],
            name=op.f("fk_submission_review_cases_workflow_instance_id_workflow_instances"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_submission_review_cases")),
        sa.UniqueConstraint(
            "submission_binding_id",
            "workflow_revision",
            name=op.f("uq_submission_review_cases_submission_binding_id_workflow_revision"),
        ),
    )
    op.create_table(
        "submission_review_decisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("review_case_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(30), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=False),
        sa.Column("actor_role", sa.String(50), nullable=False),
        sa.Column("authorized_assignment_id", sa.Uuid()),
        sa.Column("workflow_transition", sa.String(60)),
        sa.Column("workflow_revision_before", sa.Integer(), nullable=False),
        sa.Column("workflow_revision_after", sa.Integer()),
        sa.Column("evidence_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('APPROVE', 'REQUEST_CORRECTIONS', 'ESCALATE')",
            name=op.f("ck_submission_review_decisions_outcome"),
        ),
        sa.CheckConstraint(
            "length(rationale) BETWEEN 10 AND 2000",
            name=op.f("ck_submission_review_decisions_rationale"),
        ),
        sa.CheckConstraint(
            "sequence IN (1, 2)", name=op.f("ck_submission_review_decisions_sequence")
        ),
        sa.CheckConstraint(
            "(outcome = 'ESCALATE' AND workflow_transition IS NULL "
            "AND workflow_revision_after IS NULL) OR "
            "(outcome <> 'ESCALATE' AND workflow_transition IS NOT NULL "
            "AND workflow_revision_after IS NOT NULL)",
            name=op.f("ck_submission_review_decisions_workflow_result"),
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_submission_review_decisions_actor_user_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["authorized_assignment_id"],
            ["work_assignments.id"],
            name=op.f("fk_submission_review_decisions_authorized_assignment_id_work_assignments"),
        ),
        sa.ForeignKeyConstraint(
            ["review_case_id"],
            ["submission_review_cases.id"],
            name=op.f("fk_submission_review_decisions_review_case_id_submission_review_cases"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_submission_review_decisions")),
        sa.UniqueConstraint(
            "actor_user_id",
            "idempotency_key",
            name=op.f("uq_submission_review_decisions_actor_user_id_idempotency_key"),
        ),
        sa.UniqueConstraint(
            "review_case_id",
            "sequence",
            name=op.f("uq_submission_review_decisions_review_case_id_sequence"),
        ),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """
            CREATE FUNCTION reject_submission_review_case_change() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'submission review cases are immutable';
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER submission_review_cases_immutable
            BEFORE UPDATE OR DELETE ON submission_review_cases
            FOR EACH ROW EXECUTE FUNCTION reject_submission_review_case_change();

            CREATE FUNCTION reject_submission_review_decision_change() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'submission review decisions are append-only';
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER submission_review_decisions_append_only
            BEFORE UPDATE OR DELETE ON submission_review_decisions
            FOR EACH ROW EXECUTE FUNCTION reject_submission_review_decision_change();
            """
        )


def downgrade() -> None:
    environment = os.getenv("RESEARCHMAP_ENV", "development")
    if environment not in {"development", "test"}:
        raise RuntimeError(
            "RM-041 schema removal is forbidden in production; preserve review evidence"
        )
    connection = op.get_bind()
    for table in ("submission_review_decisions", "submission_review_cases"):
        if connection.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar_one():
            raise RuntimeError("RM-041 schema removal requires an empty development/test database")
    if connection.dialect.name == "postgresql":
        op.execute(
            "DROP TRIGGER submission_review_decisions_append_only ON submission_review_decisions"
        )
        op.execute("DROP FUNCTION reject_submission_review_decision_change")
        op.execute("DROP TRIGGER submission_review_cases_immutable ON submission_review_cases")
        op.execute("DROP FUNCTION reject_submission_review_case_change")
    op.drop_table("submission_review_decisions")
    op.drop_table("submission_review_cases")
