"""Governed publication requests, decisions, and allowlisted projections.

Revision ID: 20261014_0023
Revises: 20261013_0022
"""

import os

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261014_0023"
down_revision = "20261013_0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    is_postgres = op.get_bind().dialect.name == "postgresql"
    json_type = postgresql.JSONB() if is_postgres else sa.JSON()
    request_json_constraints = (
        (
            sa.CheckConstraint(
                "(metadata_fields ? 'PUBLIC_SUMMARY') = (public_summary IS NOT NULL)",
                name=op.f("ck_publication_requests_public_summary_selection"),
            ),
            sa.CheckConstraint(
                "jsonb_typeof(metadata_fields) = 'array' "
                "AND metadata_fields <@ "
                '\'["TITLE", "PUBLIC_SUMMARY", "RESEARCH_TYPE", "OUTPUT_TYPE", '
                '"FACULTY", "DEPARTMENT"]\'::jsonb '
                "AND metadata_fields @> '[\"TITLE\"]'::jsonb",
                name=op.f("ck_publication_requests_metadata_allowlist"),
            ),
        )
        if is_postgres
        else ()
    )
    record_json_constraints = (
        (
            sa.CheckConstraint(
                "jsonb_typeof(metadata_fields) = 'array' "
                "AND metadata_fields <@ "
                '\'["TITLE", "PUBLIC_SUMMARY", "RESEARCH_TYPE", "OUTPUT_TYPE", '
                '"FACULTY", "DEPARTMENT"]\'::jsonb '
                "AND metadata_fields @> '[\"TITLE\"]'::jsonb",
                name=op.f("ck_publication_records_metadata_allowlist"),
            ),
            sa.CheckConstraint(
                "(metadata_fields ? 'TITLE') = (title IS NOT NULL) "
                "AND (metadata_fields ? 'PUBLIC_SUMMARY') = (public_summary IS NOT NULL) "
                "AND (metadata_fields ? 'RESEARCH_TYPE') = (research_type IS NOT NULL) "
                "AND (metadata_fields ? 'OUTPUT_TYPE') = (output_type IS NOT NULL) "
                "AND (metadata_fields ? 'FACULTY') = (faculty_name IS NOT NULL) "
                "AND (metadata_fields ? 'DEPARTMENT') = (department_name IS NOT NULL)",
                name=op.f("ck_publication_records_selected_values"),
            ),
        )
        if is_postgres
        else ()
    )
    op.create_table(
        "publication_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("research_output_id", sa.Uuid(), nullable=False),
        sa.Column("research_work_id", sa.Uuid(), nullable=False),
        sa.Column("department_id", sa.Uuid(), nullable=False),
        sa.Column("faculty_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("metadata_fields", json_type, nullable=False),
        sa.Column("output_title", sa.String(300), nullable=False),
        sa.Column("public_summary", sa.Text()),
        sa.Column("research_type", sa.String(40), nullable=False),
        sa.Column("output_type", sa.String(20), nullable=False),
        sa.Column("faculty_name", sa.String(200), nullable=False),
        sa.Column("department_name", sa.String(200), nullable=False),
        sa.Column("rights_basis", sa.Text(), nullable=False),
        sa.Column("full_text_permission", sa.Boolean(), nullable=False),
        sa.Column("source_submission_version_id", sa.Uuid()),
        sa.Column("source_version_number", sa.Integer()),
        sa.Column("source_original_filename", sa.String(255)),
        sa.Column("source_media_type", sa.String(100)),
        sa.Column("source_sha256", sa.String(64)),
        sa.Column("source_storage_id", sa.String(32)),
        sa.Column("embargo_scope", sa.String(20), nullable=False),
        sa.Column("embargo_until", sa.DateTime(timezone=True)),
        sa.Column("eligibility_reason", sa.String(80), nullable=False),
        sa.Column("work_status", sa.String(20), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(request_digest) = 64", name=op.f("ck_publication_requests_request_digest")
        ),
        sa.CheckConstraint(
            "length(rights_basis) BETWEEN 10 AND 2000",
            name=op.f("ck_publication_requests_rights_basis"),
        ),
        sa.CheckConstraint(
            "embargo_scope IN ('NONE', 'FULL_TEXT', 'ALL_CONTENT')",
            name=op.f("ck_publication_requests_embargo_scope"),
        ),
        sa.CheckConstraint(
            "(embargo_scope = 'NONE' AND embargo_until IS NULL) OR "
            "(embargo_scope <> 'NONE' AND embargo_until IS NOT NULL)",
            name=op.f("ck_publication_requests_embargo_time"),
        ),
        sa.CheckConstraint(
            "(full_text_permission AND source_submission_version_id IS NOT NULL "
            "AND source_version_number IS NOT NULL "
            "AND source_original_filename IS NOT NULL "
            "AND source_media_type IS NOT NULL AND source_sha256 IS NOT NULL "
            "AND source_storage_id IS NOT NULL) OR "
            "(NOT full_text_permission AND source_submission_version_id IS NULL "
            "AND source_version_number IS NULL AND source_original_filename IS NULL "
            "AND source_media_type IS NULL AND source_sha256 IS NULL "
            "AND source_storage_id IS NULL)",
            name=op.f("ck_publication_requests_full_text_source"),
        ),
        *request_json_constraints,
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["departments.id"],
            name=op.f("fk_publication_requests_department_id_departments"),
        ),
        sa.ForeignKeyConstraint(
            ["faculty_id"],
            ["faculties.id"],
            name=op.f("fk_publication_requests_faculty_id_faculties"),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["users.id"], name=op.f("fk_publication_requests_requested_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["research_output_id"],
            ["research_outputs.id"],
            name=op.f("fk_publication_requests_research_output_id_research_outputs"),
        ),
        sa.ForeignKeyConstraint(
            ["research_work_id"],
            ["research_works.id"],
            name=op.f("fk_publication_requests_research_work_id_research_works"),
        ),
        sa.ForeignKeyConstraint(
            ["source_submission_version_id"],
            ["submission_versions.id"],
            name=op.f("fk_publication_requests_source_submission_version_id_submission_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_publication_requests")),
        sa.UniqueConstraint(
            "requested_by",
            "idempotency_key",
            name=op.f("uq_publication_requests_requested_by_idempotency_key"),
        ),
    )
    op.create_index(
        "ix_publication_requests_faculty_time",
        "publication_requests",
        ["faculty_id", "requested_at"],
    )
    op.create_index(
        "ix_publication_requests_output",
        "publication_requests",
        ["research_output_id", "requested_at"],
    )
    op.create_table(
        "publication_decisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("publication_request_id", sa.Uuid(), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("decided_by", sa.Uuid(), nullable=False),
        sa.Column("decided_as_role", sa.String(60), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("decision_digest", sa.String(64), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('APPROVED', 'REJECTED')", name=op.f("ck_publication_decisions_outcome")
        ),
        sa.CheckConstraint(
            "length(rationale) BETWEEN 10 AND 2000", name=op.f("ck_publication_decisions_rationale")
        ),
        sa.CheckConstraint(
            "length(decision_digest) = 64", name=op.f("ck_publication_decisions_decision_digest")
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["users.id"], name=op.f("fk_publication_decisions_decided_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["publication_request_id"],
            ["publication_requests.id"],
            name=op.f("fk_publication_decisions_publication_request_id_publication_requests"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_publication_decisions")),
        sa.UniqueConstraint(
            "publication_request_id", name=op.f("uq_publication_decisions_publication_request_id")
        ),
        sa.UniqueConstraint(
            "decided_by",
            "idempotency_key",
            name=op.f("uq_publication_decisions_decided_by_idempotency_key"),
        ),
    )
    op.create_index("ix_publication_decisions_time", "publication_decisions", ["decided_at"])
    op.create_table(
        "publication_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("public_identifier", sa.String(80), nullable=False),
        sa.Column("publication_request_id", sa.Uuid(), nullable=False),
        sa.Column("publication_decision_id", sa.Uuid(), nullable=False),
        sa.Column("research_output_id", sa.Uuid(), nullable=False),
        sa.Column("research_work_id", sa.Uuid(), nullable=False),
        sa.Column("source_submission_version_id", sa.Uuid()),
        sa.Column("source_storage_id", sa.String(32)),
        sa.Column("source_sha256", sa.String(64)),
        sa.Column("metadata_fields", json_type, nullable=False),
        sa.Column("title", sa.String(300)),
        sa.Column("public_summary", sa.Text()),
        sa.Column("research_type", sa.String(40)),
        sa.Column("output_type", sa.String(20)),
        sa.Column("faculty_name", sa.String(200)),
        sa.Column("department_name", sa.String(200)),
        sa.Column("full_text_permitted", sa.Boolean(), nullable=False),
        sa.Column("embargo_scope", sa.String(20), nullable=False),
        sa.Column("embargo_until", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "embargo_scope IN ('NONE', 'FULL_TEXT', 'ALL_CONTENT')",
            name=op.f("ck_publication_records_embargo_scope"),
        ),
        sa.CheckConstraint(
            "(embargo_scope = 'NONE' AND embargo_until IS NULL) OR "
            "(embargo_scope <> 'NONE' AND embargo_until IS NOT NULL)",
            name=op.f("ck_publication_records_embargo_time"),
        ),
        sa.CheckConstraint(
            "(full_text_permitted AND source_submission_version_id IS NOT NULL "
            "AND source_storage_id IS NOT NULL AND source_sha256 IS NOT NULL) OR "
            "(NOT full_text_permitted AND source_submission_version_id IS NULL "
            "AND source_storage_id IS NULL AND source_sha256 IS NULL)",
            name=op.f("ck_publication_records_full_text_source"),
        ),
        *record_json_constraints,
        sa.ForeignKeyConstraint(
            ["publication_decision_id"],
            ["publication_decisions.id"],
            name=op.f("fk_publication_records_publication_decision_id_publication_decisions"),
        ),
        sa.ForeignKeyConstraint(
            ["publication_request_id"],
            ["publication_requests.id"],
            name=op.f("fk_publication_records_publication_request_id_publication_requests"),
        ),
        sa.ForeignKeyConstraint(
            ["research_output_id"],
            ["research_outputs.id"],
            name=op.f("fk_publication_records_research_output_id_research_outputs"),
        ),
        sa.ForeignKeyConstraint(
            ["research_work_id"],
            ["research_works.id"],
            name=op.f("fk_publication_records_research_work_id_research_works"),
        ),
        sa.ForeignKeyConstraint(
            ["source_submission_version_id"],
            ["submission_versions.id"],
            name=op.f("fk_publication_records_source_submission_version_id_submission_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_publication_records")),
        sa.UniqueConstraint(
            "public_identifier", name=op.f("uq_publication_records_public_identifier")
        ),
        sa.UniqueConstraint(
            "publication_request_id", name=op.f("uq_publication_records_publication_request_id")
        ),
        sa.UniqueConstraint(
            "publication_decision_id", name=op.f("uq_publication_records_publication_decision_id")
        ),
        sa.UniqueConstraint(
            "research_output_id", name=op.f("uq_publication_records_research_output_id")
        ),
    )
    op.create_index("ix_publication_records_created", "publication_records", ["created_at"])
    if is_postgres:
        op.execute("""
            CREATE FUNCTION forbid_publication_evidence_change() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'publication evidence is immutable';
            END;
            $$ LANGUAGE plpgsql
        """)
        for table in ("publication_requests", "publication_decisions", "publication_records"):
            op.execute(
                f"CREATE TRIGGER trg_{table}_immutable BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION forbid_publication_evidence_change()"
            )


def downgrade() -> None:
    if os.getenv("RESEARCHMAP_ENV", "development") not in {"development", "test"}:
        raise RuntimeError("RM-070 publication evidence removal is forbidden in production")
    connection = op.get_bind()
    for table in ("publication_records", "publication_decisions", "publication_requests"):
        if connection.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar_one():
            raise RuntimeError("RM-070 schema removal requires an empty development/test database")
    if connection.dialect.name == "postgresql":
        for table in ("publication_records", "publication_decisions", "publication_requests"):
            op.execute(f"DROP TRIGGER trg_{table}_immutable ON {table}")
        op.execute("DROP FUNCTION forbid_publication_evidence_change()")
    op.drop_index("ix_publication_records_created", table_name="publication_records")
    op.drop_table("publication_records")
    op.drop_index("ix_publication_decisions_time", table_name="publication_decisions")
    op.drop_table("publication_decisions")
    op.drop_index("ix_publication_requests_output", table_name="publication_requests")
    op.drop_index("ix_publication_requests_faculty_time", table_name="publication_requests")
    op.drop_table("publication_requests")
