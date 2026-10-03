"""Validated historical pilot import (RM-082).

- ResearchWorks gain an origin. An imported work has no proposal, revision or decision;
  it names its import record instead (ADR-014). No proposal decision is fabricated.
- Workflow templates gain a purpose, so a ``HISTORICAL_IMPORT`` template per research type
  can sit beside the standard one without replacing it.
- The ``imports`` module's staging and provenance tables.

Revision ID: 20261018_0027
Revises: 20261017_0026
"""

import os
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, UUID, uuid5

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261018_0027"
down_revision = "20261017_0026"
branch_labels = None
depends_on = None

POLICY_VERSION = "v1-implementation-policies@2026-09-21"
RESEARCH_TYPES = (
    ("BSC_PROJECT", "BSc project"),
    ("MASTERS_THESIS", "Master's thesis"),
    ("FACULTY_RESEARCH", "Faculty research"),
)
IMPORT_TABLES = ("import_approvals", "import_reconciliations", "import_records", "import_batches")
EVIDENCE_TABLES = ("import_approvals", "import_reconciliations")


def _id(*parts: str) -> UUID:
    """Stable identifiers, so every database seeds the same import templates."""
    return uuid5(NAMESPACE_URL, "researchmap:workflow:import:" + ":".join(parts))


def _json() -> sa.types.TypeEngine[object]:
    return postgresql.JSONB() if op.get_bind().dialect.name == "postgresql" else sa.JSON()


ORIGIN_CHECK = (
    "(origin = 'PROPOSAL' AND proposal_id IS NOT NULL AND proposal_version_id IS NOT NULL"
    " AND decision_id IS NOT NULL AND import_reference IS NULL)"
    " OR (origin = 'IMPORT' AND proposal_id IS NULL AND proposal_version_id IS NULL"
    " AND decision_id IS NULL AND import_reference IS NOT NULL)"
)


def _origin() -> None:
    # Batch mode, so SQLite (the migration round-trip test) can alter the columns too.
    with op.batch_alter_table("research_works") as batch:
        batch.add_column(
            sa.Column("origin", sa.String(20), nullable=False, server_default="PROPOSAL")
        )
        batch.add_column(sa.Column("import_reference", sa.String(200)))
        for column in ("proposal_id", "proposal_version_id", "decision_id"):
            batch.alter_column(column, existing_type=sa.Uuid(), nullable=True)
        batch.create_unique_constraint("uq_research_works_import_reference", ["import_reference"])
        batch.create_check_constraint("ck_research_works_origin", ORIGIN_CHECK)


def _template_purpose() -> None:
    op.drop_index("uq_workflow_templates_active", table_name="workflow_templates")
    with op.batch_alter_table("workflow_templates") as batch:
        batch.add_column(
            sa.Column("purpose", sa.String(30), nullable=False, server_default="STANDARD")
        )
        batch.create_check_constraint(
            "ck_workflow_templates_purpose", "purpose IN ('STANDARD', 'HISTORICAL_IMPORT')"
        )
        batch.drop_constraint("uq_workflow_templates_research_type_version", type_="unique")
        batch.create_unique_constraint(
            "uq_workflow_templates_research_type_purpose_version",
            ["research_type", "purpose", "version"],
        )
    op.create_index(
        "uq_workflow_templates_active",
        "workflow_templates",
        ["research_type", "purpose"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
        sqlite_where=sa.text("status = 'active'"),
    )


def _seed_import_templates() -> None:
    """One template per research type: Completed, then Archived, and one document."""
    connection = op.get_bind()
    now = datetime(2026, 10, 18, tzinfo=UTC)
    templates = sa.table(
        "workflow_templates",
        sa.column("id", sa.Uuid()),
        sa.column("research_type", sa.String()),
        sa.column("purpose", sa.String()),
        sa.column("version", sa.Integer()),
        sa.column("name", sa.String()),
        sa.column("status", sa.String()),
        sa.column("policy_version", sa.String()),
        sa.column("activated_at", sa.DateTime(timezone=True)),
    )
    stages = sa.table(
        "workflow_stages",
        sa.column("id", sa.Uuid()),
        sa.column("template_id", sa.Uuid()),
        sa.column("code", sa.String()),
        sa.column("name", sa.String()),
        sa.column("sequence", sa.Integer()),
        sa.column("responsible", sa.String()),
        sa.column("work_status", sa.String()),
    )
    transitions = sa.table(
        "workflow_transitions",
        sa.column("id", sa.Uuid()),
        sa.column("template_id", sa.Uuid()),
        sa.column("code", sa.String()),
        sa.column("label", sa.String()),
        sa.column("from_stage_id", sa.Uuid()),
        sa.column("to_stage_id", sa.Uuid()),
        sa.column("comment_required", sa.Boolean()),
        sa.column("sequence", sa.Integer()),
    )
    requirements = sa.table(
        "submission_requirements",
        sa.column("id", sa.Uuid()),
        sa.column("template_id", sa.Uuid()),
        sa.column("stage_code", sa.String()),
        sa.column("code", sa.String()),
        sa.column("label", sa.String()),
        sa.column("sequence", sa.Integer()),
    )
    for research_type, label in RESEARCH_TYPES:
        template_id = _id(research_type, "1")
        completed = _id(research_type, "1", "stage", "COMPLETED")
        archived = _id(research_type, "1", "stage", "ARCHIVED")
        connection.execute(
            templates.insert().values(
                id=template_id,
                research_type=research_type,
                purpose="HISTORICAL_IMPORT",
                version=1,
                name=f"Historical import ({label})",
                status="active",
                policy_version=POLICY_VERSION,
                activated_at=now,
            )
        )
        connection.execute(
            stages.insert(),
            [
                {
                    "id": completed,
                    "template_id": template_id,
                    "code": "COMPLETED",
                    "name": "Completed (imported)",
                    "sequence": 1,
                    "responsible": "research_administrator",
                    "work_status": "completed",
                },
                {
                    "id": archived,
                    "template_id": template_id,
                    "code": "ARCHIVED",
                    "name": "Archived",
                    "sequence": 2,
                    "responsible": None,
                    "work_status": "archived",
                },
            ],
        )
        connection.execute(
            transitions.insert().values(
                id=_id(research_type, "1", "transition", "ARCHIVE"),
                template_id=template_id,
                code="ARCHIVE",
                label="Archive",
                from_stage_id=completed,
                to_stage_id=archived,
                comment_required=False,
                sequence=1,
            )
        )
        connection.execute(
            requirements.insert().values(
                id=_id(research_type, "1", "requirement", "HISTORICAL_DOCUMENT"),
                template_id=template_id,
                stage_code="COMPLETED",
                code="HISTORICAL_DOCUMENT",
                label="Historical document",
                sequence=1,
            )
        )


def _import_tables() -> None:
    json_type = _json()
    op.create_table(
        "import_batches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("department_id", sa.Uuid(), nullable=False),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("schema_version", sa.String(40), nullable=False),
        sa.Column("manifest_sha256", sa.String(64), nullable=False),
        sa.Column("record_count", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("validation_digest", sa.String(64)),
        sa.Column("validated_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("committed_by", sa.Uuid()),
        sa.Column("committed_at", sa.DateTime(timezone=True)),
        sa.Column("superseded_by", sa.Uuid()),
        sa.Column("superseded_at", sa.DateTime(timezone=True)),
        sa.Column("supersession_rationale", sa.Text()),
        sa.CheckConstraint(
            "state IN ('STAGED', 'VALIDATED', 'APPROVED', 'REJECTED', 'COMMITTED', 'SUPERSEDED')",
            name=op.f("ck_import_batches_state"),
        ),
        sa.CheckConstraint(
            "record_count BETWEEN 1 AND 500", name=op.f("ck_import_batches_record_count")
        ),
        sa.CheckConstraint(
            "length(manifest_sha256) = 64", name=op.f("ck_import_batches_manifest_sha256")
        ),
        sa.CheckConstraint(
            "(validation_digest IS NULL) = (validated_at IS NULL)",
            name=op.f("ck_import_batches_validation"),
        ),
        sa.CheckConstraint(
            "(state IN ('COMMITTED', 'SUPERSEDED')) = (committed_at IS NOT NULL)"
            " AND (committed_at IS NULL) = (committed_by IS NULL)",
            name=op.f("ck_import_batches_commit"),
        ),
        sa.CheckConstraint(
            "(state = 'SUPERSEDED') = (superseded_at IS NOT NULL)"
            " AND (superseded_at IS NULL) = (superseded_by IS NULL)"
            " AND (superseded_at IS NULL) = (supersession_rationale IS NULL)",
            name=op.f("ck_import_batches_supersession"),
        ),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["departments.id"],
            name=op.f("fk_import_batches_department_id_departments"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_import_batches_created_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["committed_by"], ["users.id"], name=op.f("fk_import_batches_committed_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["superseded_by"], ["users.id"], name=op.f("fk_import_batches_superseded_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_batches")),
        sa.UniqueConstraint(
            "created_by",
            "idempotency_key",
            name=op.f("uq_import_batches_created_by_idempotency_key"),
        ),
    )
    op.create_index(
        "ix_import_batches_department", "import_batches", ["department_id", "created_at"]
    )
    op.create_table(
        "import_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.String(120), nullable=False),
        sa.Column("payload", json_type, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("issues", json_type, nullable=False),
        sa.Column("declared_sha256", sa.String(64)),
        sa.Column("declared_filename", sa.String(255)),
        sa.Column("storage_id", sa.String(32)),
        sa.Column("file_sha256", sa.String(64)),
        sa.Column("file_size", sa.BigInteger()),
        sa.Column("media_type", sa.String(100)),
        sa.Column("scan_status", sa.String(20), nullable=False),
        sa.Column("scanner", sa.String(40)),
        sa.Column("scanner_version", sa.String(200)),
        sa.Column("scan_finding", sa.String(200)),
        sa.Column("scanned_at", sa.DateTime(timezone=True)),
        sa.Column("research_work_id", sa.Uuid()),
        sa.Column("submission_version_id", sa.Uuid()),
        sa.Column("committed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('PENDING', 'VALID', 'BLOCKED', 'EXCLUDED', 'COMMITTED')",
            name=op.f("ck_import_records_status"),
        ),
        sa.CheckConstraint(
            "scan_status IN ('MISSING', 'PENDING_SCAN', 'CLEAN', 'INFECTED')",
            name=op.f("ck_import_records_scan_status"),
        ),
        sa.CheckConstraint("ordinal >= 1", name=op.f("ck_import_records_ordinal")),
        sa.CheckConstraint(
            "(status = 'COMMITTED') = (research_work_id IS NOT NULL"
            " AND submission_version_id IS NOT NULL AND committed_at IS NOT NULL)",
            name=op.f("ck_import_records_commit"),
        ),
        sa.CheckConstraint(
            "(scan_status = 'MISSING') = (storage_id IS NULL)",
            name=op.f("ck_import_records_file"),
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["import_batches.id"],
            name=op.f("fk_import_records_batch_id_import_batches"),
        ),
        sa.ForeignKeyConstraint(
            ["research_work_id"],
            ["research_works.id"],
            name=op.f("fk_import_records_research_work_id_research_works"),
        ),
        sa.ForeignKeyConstraint(
            ["submission_version_id"],
            ["submission_versions.id"],
            name=op.f("fk_import_records_submission_version_id_submission_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_records")),
        sa.UniqueConstraint(
            "batch_id", "source_id", name=op.f("uq_import_records_batch_id_source_id")
        ),
        sa.UniqueConstraint("batch_id", "ordinal", name=op.f("uq_import_records_batch_id_ordinal")),
        sa.UniqueConstraint("storage_id", name=op.f("uq_import_records_storage_id")),
    )
    op.create_table(
        "import_reconciliations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("record_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("subject", sa.String(320), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("target_id", sa.Uuid()),
        sa.Column("rationale", sa.Text()),
        sa.Column("decided_by", sa.Uuid(), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('PERSON', 'RESEARCH_AREA', 'DUPLICATE', 'RECORD')",
            name=op.f("ck_import_reconciliations_kind"),
        ),
        sa.CheckConstraint(
            "decision IN ('MAPPED', 'NOT_DUPLICATE', 'EXCLUDED', 'INCLUDED')",
            name=op.f("ck_import_reconciliations_decision"),
        ),
        sa.CheckConstraint(
            "(decision = 'MAPPED') = (target_id IS NOT NULL)",
            name=op.f("ck_import_reconciliations_target"),
        ),
        sa.CheckConstraint(
            "rationale IS NULL OR length(rationale) BETWEEN 10 AND 2000",
            name=op.f("ck_import_reconciliations_rationale"),
        ),
        sa.ForeignKeyConstraint(
            ["record_id"],
            ["import_records.id"],
            name=op.f("fk_import_reconciliations_record_id_import_records"),
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["users.id"], name=op.f("fk_import_reconciliations_decided_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_reconciliations")),
    )
    op.create_index(
        "ix_import_reconciliations_record",
        "import_reconciliations",
        ["record_id", "kind", "subject", "decided_at"],
    )
    op.create_table(
        "import_approvals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("validation_digest", sa.String(64), nullable=False),
        sa.Column("decided_by", sa.Uuid(), nullable=False),
        sa.Column("decided_as_role", sa.String(60), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('APPROVED', 'REJECTED')", name=op.f("ck_import_approvals_outcome")
        ),
        sa.CheckConstraint(
            "length(rationale) BETWEEN 10 AND 2000", name=op.f("ck_import_approvals_rationale")
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["import_batches.id"],
            name=op.f("fk_import_approvals_batch_id_import_batches"),
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["users.id"], name=op.f("fk_import_approvals_decided_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_approvals")),
        sa.UniqueConstraint(
            "decided_by",
            "idempotency_key",
            name=op.f("uq_import_approvals_decided_by_idempotency_key"),
        ),
    )
    op.create_index("ix_import_approvals_batch", "import_approvals", ["batch_id", "decided_at"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION forbid_import_evidence_change() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'import evidence is immutable';
            END;
            $$ LANGUAGE plpgsql
        """)
        for table in EVIDENCE_TABLES:
            op.execute(
                f"CREATE TRIGGER trg_{table}_immutable BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION forbid_import_evidence_change()"
            )


_KEEP_PROVENANCE = """
    CREATE OR REPLACE FUNCTION research_works_keep_provenance() RETURNS trigger AS $$
    BEGIN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'research_works rows are never deleted';
        END IF;
        IF NEW.proposal_id IS DISTINCT FROM OLD.proposal_id
            OR NEW.proposal_version_id IS DISTINCT FROM OLD.proposal_version_id
            OR NEW.decision_id IS DISTINCT FROM OLD.decision_id
            OR NEW.created_by IS DISTINCT FROM OLD.created_by
            OR NEW.created_at IS DISTINCT FROM OLD.created_at{extra} THEN
            RAISE EXCEPTION 'research_works provenance is immutable';
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql
"""
_RETIRE_ONLY = """
    CREATE OR REPLACE FUNCTION workflow_templates_retire_only() RETURNS trigger AS $$
    BEGIN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'workflow template versions are never deleted';
        END IF;
        IF NEW.id IS DISTINCT FROM OLD.id
            OR NEW.research_type IS DISTINCT FROM OLD.research_type
            OR NEW.version IS DISTINCT FROM OLD.version
            OR NEW.name IS DISTINCT FROM OLD.name
            OR NEW.policy_version IS DISTINCT FROM OLD.policy_version
            OR NEW.activated_at IS DISTINCT FROM OLD.activated_at{extra}
            OR (OLD.status = 'retired' AND (NEW.status IS DISTINCT FROM OLD.status
                OR NEW.retired_at IS DISTINCT FROM OLD.retired_at)) THEN
            RAISE EXCEPTION 'workflow template versions are immutable; only retiring is allowed';
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql
"""


def upgrade() -> None:
    _origin()
    _template_purpose()
    if op.get_bind().dialect.name == "postgresql":
        # Where a work came from, and what a template is for, never change either.
        op.execute(
            _KEEP_PROVENANCE.format(
                extra="\n            OR NEW.origin IS DISTINCT FROM OLD.origin"
                "\n            OR NEW.import_reference IS DISTINCT FROM OLD.import_reference"
            )
        )
        op.execute(
            _RETIRE_ONLY.format(extra="\n            OR NEW.purpose IS DISTINCT FROM OLD.purpose")
        )
    _seed_import_templates()
    _import_tables()


def downgrade() -> None:
    if os.getenv("RESEARCHMAP_ENV", "development") not in {"development", "test"}:
        raise RuntimeError("RM-082 import provenance removal is forbidden in production")
    connection = op.get_bind()
    for table in IMPORT_TABLES:
        if connection.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar_one():
            raise RuntimeError("RM-082 schema removal requires an empty development/test database")
    if connection.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM research_works WHERE origin = 'IMPORT')")
    ).scalar_one():
        raise RuntimeError("RM-082 schema removal requires no imported research works")
    if connection.dialect.name == "postgresql":
        for table in EVIDENCE_TABLES:
            op.execute(f"DROP TRIGGER trg_{table}_immutable ON {table}")
        op.execute("DROP FUNCTION forbid_import_evidence_change()")
    op.drop_index("ix_import_approvals_batch", table_name="import_approvals")
    op.drop_table("import_approvals")
    op.drop_index("ix_import_reconciliations_record", table_name="import_reconciliations")
    op.drop_table("import_reconciliations")
    op.drop_table("import_records")
    op.drop_index("ix_import_batches_department", table_name="import_batches")
    op.drop_table("import_batches")

    import_templates = sa.text(
        "SELECT id FROM workflow_templates WHERE purpose = 'HISTORICAL_IMPORT'"
    )
    template_ids = [row[0] for row in connection.execute(import_templates)]
    if template_ids:
        # Development and test only (checked above): the seeded definitions are removed
        # with their immutability triggers briefly disabled, as no work used them.
        guarded = {
            "submission_requirements": "submission_requirements_immutable",
            "workflow_transitions": "workflow_transitions_immutable",
            "workflow_stages": "workflow_stages_immutable",
            "workflow_templates": "workflow_templates_retire_only",
        }
        postgres = connection.dialect.name == "postgresql"
        ids = sa.bindparam("ids", expanding=True)
        for table, trigger in guarded.items():
            if postgres:
                op.execute(f"ALTER TABLE {table} DISABLE TRIGGER {trigger}")
            column = "id" if table == "workflow_templates" else "template_id"
            connection.execute(
                sa.text(f"DELETE FROM {table} WHERE {column} IN :ids").bindparams(ids),
                {"ids": template_ids},
            )
            if postgres:
                op.execute(f"ALTER TABLE {table} ENABLE TRIGGER {trigger}")
    if connection.dialect.name == "postgresql":
        op.execute(_KEEP_PROVENANCE.format(extra=""))
        op.execute(_RETIRE_ONLY.format(extra=""))
    op.drop_index("uq_workflow_templates_active", table_name="workflow_templates")
    with op.batch_alter_table("workflow_templates") as batch:
        batch.drop_constraint("uq_workflow_templates_research_type_purpose_version", type_="unique")
        batch.create_unique_constraint(
            "uq_workflow_templates_research_type_version", ["research_type", "version"]
        )
        batch.drop_constraint("ck_workflow_templates_purpose", type_="check")
        batch.drop_column("purpose")
    op.create_index(
        "uq_workflow_templates_active",
        "workflow_templates",
        ["research_type"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
        sqlite_where=sa.text("status = 'active'"),
    )
    with op.batch_alter_table("research_works") as batch:
        batch.drop_constraint("ck_research_works_origin", type_="check")
        batch.drop_constraint("uq_research_works_import_reference", type_="unique")
        for column in ("proposal_id", "proposal_version_id", "decision_id"):
            batch.alter_column(column, existing_type=sa.Uuid(), nullable=False)
        batch.drop_column("import_reference")
        batch.drop_column("origin")
