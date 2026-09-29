"""Versioned faculty standards and deterministic compliance reports.

Revision ID: 20261006_0015
Revises: 20261005_0014
"""

import os

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261006_0015"
down_revision = "20261005_0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "standard_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("faculty_id", sa.Uuid(), nullable=False),
        sa.Column("research_type", sa.String(30), nullable=False),
        sa.Column("submission_requirement_code", sa.String(40), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "research_type IN ('BSC_PROJECT', 'MASTERS_THESIS', 'FACULTY_RESEARCH')",
            name=op.f("ck_standard_profiles_research_type"),
        ),
        sa.CheckConstraint(
            "length(submission_requirement_code) BETWEEN 1 AND 40",
            name=op.f("ck_standard_profiles_requirement_code"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_standard_profiles_created_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["faculty_id"], ["faculties.id"], name=op.f("fk_standard_profiles_faculty_id_faculties")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_standard_profiles")),
        sa.UniqueConstraint(
            "faculty_id",
            "research_type",
            "submission_requirement_code",
            name=op.f("uq_standard_profiles_faculty_id_research_type_submission_requirement_code"),
        ),
    )
    op.create_table(
        "standard_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("rules_schema_version", sa.Integer(), nullable=False),
        sa.Column("rules", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("validated_by", sa.Uuid()),
        sa.Column("validated_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("version_number >= 1", name=op.f("ck_standard_versions_version_number")),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'VALIDATED')", name=op.f("ck_standard_versions_status")
        ),
        sa.CheckConstraint(
            "rules_schema_version = 1", name=op.f("ck_standard_versions_rules_schema_version")
        ),
        sa.CheckConstraint(
            "(status = 'DRAFT' AND validated_by IS NULL AND validated_at IS NULL) OR "
            "(status = 'VALIDATED' AND validated_by IS NOT NULL AND validated_at IS NOT NULL)",
            name=op.f("ck_standard_versions_validation"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_standard_versions_created_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["standard_profiles.id"],
            name=op.f("fk_standard_versions_profile_id_standard_profiles"),
        ),
        sa.ForeignKeyConstraint(
            ["validated_by"], ["users.id"], name=op.f("fk_standard_versions_validated_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_standard_versions")),
        sa.UniqueConstraint(
            "profile_id",
            "version_number",
            name=op.f("uq_standard_versions_profile_id_version_number"),
        ),
    )
    op.create_table(
        "standard_activations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("standard_version_id", sa.Uuid(), nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("activated_by", sa.Uuid(), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(rationale) BETWEEN 10 AND 2000", name=op.f("ck_standard_activations_rationale")
        ),
        sa.ForeignKeyConstraint(
            ["activated_by"], ["users.id"], name=op.f("fk_standard_activations_activated_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["standard_profiles.id"],
            name=op.f("fk_standard_activations_profile_id_standard_profiles"),
        ),
        sa.ForeignKeyConstraint(
            ["standard_version_id"],
            ["standard_versions.id"],
            name=op.f("fk_standard_activations_standard_version_id_standard_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_standard_activations")),
        sa.UniqueConstraint(
            "profile_id",
            "effective_at",
            name=op.f("uq_standard_activations_profile_id_effective_at"),
        ),
        sa.UniqueConstraint(
            "standard_version_id", name=op.f("uq_standard_activations_standard_version_id")
        ),
    )
    op.create_index(
        "ix_standard_activations_effective", "standard_activations", ["profile_id", "effective_at"]
    )
    op.create_table(
        "compliance_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("submission_version_id", sa.Uuid(), nullable=False),
        sa.Column("processing_run_id", sa.Uuid(), nullable=False),
        sa.Column("standard_version_id", sa.Uuid()),
        sa.Column("activation_id", sa.Uuid()),
        sa.Column("retry_of_run_id", sa.Uuid()),
        sa.Column("job_id", sa.Uuid()),
        sa.Column("requested_by", sa.Uuid()),
        sa.Column("idempotency_key", sa.String(100)),
        sa.Column("run_kind", sa.String(20), nullable=False),
        sa.Column("binding_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("engine_version", sa.String(80), nullable=False),
        sa.Column("input_digest", sa.String(64), nullable=False),
        sa.Column("failure_code", sa.String(80)),
        sa.Column("failure_retryable", sa.Boolean(), nullable=False),
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "run_kind IN ('SUBMITTED', 'PRE_SUBMISSION')", name=op.f("ck_compliance_runs_run_kind")
        ),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'PROCESSING', 'COMPLETE', 'FAILED', 'NO_APPLICABLE_STANDARD')",
            name=op.f("ck_compliance_runs_status"),
        ),
        sa.CheckConstraint(
            "length(input_digest) = 64", name=op.f("ck_compliance_runs_input_digest")
        ),
        sa.CheckConstraint(
            "(requested_by IS NULL AND idempotency_key IS NULL) OR "
            "(requested_by IS NOT NULL AND idempotency_key IS NOT NULL)",
            name=op.f("ck_compliance_runs_request_identity"),
        ),
        sa.CheckConstraint(
            "(standard_version_id IS NULL) = (activation_id IS NULL)",
            name=op.f("ck_compliance_runs_standard_provenance"),
        ),
        sa.CheckConstraint(
            "status <> 'NO_APPLICABLE_STANDARD' OR standard_version_id IS NULL",
            name=op.f("ck_compliance_runs_no_standard"),
        ),
        sa.CheckConstraint(
            "(status IN ('QUEUED', 'PROCESSING') AND completed_at IS NULL) OR "
            "(status IN ('COMPLETE', 'FAILED', 'NO_APPLICABLE_STANDARD') "
            "AND completed_at IS NOT NULL)",
            name=op.f("ck_compliance_runs_terminal_time"),
        ),
        sa.CheckConstraint(
            "status <> 'FAILED' OR failure_code IS NOT NULL",
            name=op.f("ck_compliance_runs_failed_reason"),
        ),
        sa.ForeignKeyConstraint(
            ["activation_id"],
            ["standard_activations.id"],
            name=op.f("fk_compliance_runs_activation_id_standard_activations"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["background_jobs.id"],
            name=op.f("fk_compliance_runs_job_id_background_jobs"),
        ),
        sa.ForeignKeyConstraint(
            ["processing_run_id"],
            ["document_processing_runs.id"],
            name=op.f("fk_compliance_runs_processing_run_id_document_processing_runs"),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["users.id"], name=op.f("fk_compliance_runs_requested_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["retry_of_run_id"],
            ["compliance_runs.id"],
            name=op.f("fk_compliance_runs_retry_of_run_id_compliance_runs"),
        ),
        sa.ForeignKeyConstraint(
            ["standard_version_id"],
            ["standard_versions.id"],
            name=op.f("fk_compliance_runs_standard_version_id_standard_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["submission_version_id"],
            ["submission_versions.id"],
            name=op.f("fk_compliance_runs_submission_version_id_submission_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_compliance_runs")),
        sa.UniqueConstraint("job_id", name=op.f("uq_compliance_runs_job_id")),
    )
    op.create_index(
        "ix_compliance_runs_version_time", "compliance_runs", ["submission_version_id", "queued_at"]
    )
    op.create_index(
        "uq_compliance_runs_initial_digest",
        "compliance_runs",
        ["input_digest"],
        unique=True,
        postgresql_where=sa.text("retry_of_run_id IS NULL"),
    )
    op.create_index(
        "uq_compliance_runs_retry_of",
        "compliance_runs",
        ["retry_of_run_id"],
        unique=True,
        postgresql_where=sa.text("retry_of_run_id IS NOT NULL"),
    )
    op.create_index(
        "uq_compliance_runs_request_key",
        "compliance_runs",
        ["requested_by", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("requested_by IS NOT NULL"),
    )
    op.create_table(
        "compliance_findings",
        sa.Column("compliance_run_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("rule_id", sa.String(100), nullable=False),
        sa.Column("rule_type", sa.String(40), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("expected_value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("actual_value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("advisory_evidence", sa.Boolean(), nullable=False),
        sa.CheckConstraint("ordinal >= 1", name=op.f("ck_compliance_findings_ordinal")),
        sa.CheckConstraint(
            "outcome IN ('PASS', 'FAIL', 'NOT_EVALUATED')",
            name=op.f("ck_compliance_findings_outcome"),
        ),
        sa.CheckConstraint(
            "severity IN ('INFO', 'WARNING', 'ERROR')", name=op.f("ck_compliance_findings_severity")
        ),
        sa.ForeignKeyConstraint(
            ["compliance_run_id"],
            ["compliance_runs.id"],
            name=op.f("fk_compliance_findings_compliance_run_id_compliance_runs"),
        ),
        sa.PrimaryKeyConstraint(
            "compliance_run_id", "ordinal", name=op.f("pk_compliance_findings")
        ),
    )

    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """
        CREATE FUNCTION guard_standard_profile_history() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'standard profile scope is immutable';
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER standard_profiles_immutable
        BEFORE UPDATE OR DELETE ON standard_profiles
        FOR EACH ROW EXECUTE FUNCTION guard_standard_profile_history();

        CREATE FUNCTION guard_standard_version_history() RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.status <> 'DRAFT' OR EXISTS (
                    SELECT 1 FROM standard_activations WHERE standard_version_id = OLD.id
                ) OR EXISTS (
                    SELECT 1 FROM compliance_runs WHERE standard_version_id = OLD.id
                ) THEN
                    RAISE EXCEPTION 'frozen standard versions are immutable';
                END IF;
                RETURN OLD;
            END IF;
            IF OLD.status <> 'DRAFT' THEN
                RAISE EXCEPTION 'frozen standard versions are immutable';
            END IF;
            IF NEW.id <> OLD.id OR NEW.profile_id <> OLD.profile_id
               OR NEW.version_number <> OLD.version_number OR NEW.created_by <> OLD.created_by
               OR NEW.created_at <> OLD.created_at THEN
                RAISE EXCEPTION 'standard version identity is immutable';
            END IF;
            IF NEW.status NOT IN ('DRAFT', 'VALIDATED') THEN
                RAISE EXCEPTION 'invalid standard version transition';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER standard_versions_guard
        BEFORE UPDATE OR DELETE ON standard_versions
        FOR EACH ROW EXECUTE FUNCTION guard_standard_version_history();

        CREATE FUNCTION reject_standard_activation_change() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'standard activation history is append-only';
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER standard_activations_append_only
        BEFORE UPDATE OR DELETE ON standard_activations
        FOR EACH ROW EXECUTE FUNCTION reject_standard_activation_change();

        CREATE FUNCTION guard_compliance_run_history() RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'compliance runs are immutable';
            END IF;
            IF OLD.status IN ('COMPLETE', 'FAILED', 'NO_APPLICABLE_STANDARD') THEN
                RAISE EXCEPTION 'terminal compliance runs are immutable';
            END IF;
            IF NEW.id <> OLD.id OR NEW.submission_version_id <> OLD.submission_version_id
               OR NEW.processing_run_id <> OLD.processing_run_id
               OR NEW.standard_version_id IS DISTINCT FROM OLD.standard_version_id
               OR NEW.activation_id IS DISTINCT FROM OLD.activation_id
               OR NEW.retry_of_run_id IS DISTINCT FROM OLD.retry_of_run_id
               OR NEW.requested_by IS DISTINCT FROM OLD.requested_by
               OR NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key
               OR NEW.run_kind <> OLD.run_kind OR NEW.binding_time <> OLD.binding_time
               OR NEW.engine_version <> OLD.engine_version OR NEW.input_digest <> OLD.input_digest
               OR NEW.queued_at <> OLD.queued_at THEN
                RAISE EXCEPTION 'compliance run provenance is immutable';
            END IF;
            IF NOT ((OLD.status = 'QUEUED'
                     AND NEW.status IN ('QUEUED', 'PROCESSING', 'NO_APPLICABLE_STANDARD'))
                OR (OLD.status = 'PROCESSING'
                    AND NEW.status IN ('PROCESSING', 'COMPLETE', 'FAILED'))) THEN
                RAISE EXCEPTION 'invalid compliance run transition';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER compliance_runs_guard
        BEFORE UPDATE OR DELETE ON compliance_runs
        FOR EACH ROW EXECUTE FUNCTION guard_compliance_run_history();

        CREATE FUNCTION guard_compliance_finding_history() RETURNS trigger AS $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM compliance_runs
                WHERE id = COALESCE(NEW.compliance_run_id, OLD.compliance_run_id)
                  AND status IN ('COMPLETE', 'FAILED', 'NO_APPLICABLE_STANDARD')
            ) THEN
                RAISE EXCEPTION 'terminal compliance findings are immutable';
            END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER compliance_findings_guard
        BEFORE INSERT OR UPDATE OR DELETE ON compliance_findings
        FOR EACH ROW EXECUTE FUNCTION guard_compliance_finding_history();
            """
        )


def downgrade() -> None:
    environment = os.getenv("RESEARCHMAP_ENV", "development")
    if environment not in {"development", "test"}:
        raise RuntimeError(
            "RM-040 schema removal is forbidden outside an empty development/test environment; "
            "disable writers, workers and UI while preserving evidence instead"
        )
    connection = op.get_bind()
    for table in (
        "compliance_findings",
        "compliance_runs",
        "standard_activations",
        "standard_versions",
        "standard_profiles",
    ):
        if connection.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar_one():
            raise RuntimeError(
                "RM-040 schema removal requires empty derived and authoritative tables"
            )
    if connection.dialect.name == "postgresql":
        op.execute("DROP TRIGGER compliance_findings_guard ON compliance_findings")
        op.execute("DROP FUNCTION guard_compliance_finding_history")
        op.execute("DROP TRIGGER compliance_runs_guard ON compliance_runs")
        op.execute("DROP FUNCTION guard_compliance_run_history")
        op.execute("DROP TRIGGER standard_activations_append_only ON standard_activations")
        op.execute("DROP FUNCTION reject_standard_activation_change")
        op.execute("DROP TRIGGER standard_versions_guard ON standard_versions")
        op.execute("DROP FUNCTION guard_standard_version_history")
        op.execute("DROP TRIGGER standard_profiles_immutable ON standard_profiles")
        op.execute("DROP FUNCTION guard_standard_profile_history")
    op.drop_table("compliance_findings")
    op.drop_index("uq_compliance_runs_request_key", table_name="compliance_runs")
    op.drop_index("uq_compliance_runs_retry_of", table_name="compliance_runs")
    op.drop_index("uq_compliance_runs_initial_digest", table_name="compliance_runs")
    op.drop_index("ix_compliance_runs_version_time", table_name="compliance_runs")
    op.drop_table("compliance_runs")
    op.drop_index("ix_standard_activations_effective", table_name="standard_activations")
    op.drop_table("standard_activations")
    op.drop_table("standard_versions")
    op.drop_table("standard_profiles")
