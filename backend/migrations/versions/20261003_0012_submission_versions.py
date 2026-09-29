"""Immutable submission versions, malware scans and submission evidence.

Adds the versions researchers upload, their scan results, the binding of the exact
version each submission transition submits, and marks the V1 submission transitions that
require that evidence (RM-031, issue #23).

Revision ID: 20261003_0012
Revises: 20261002_0011
Create Date: 2026-10-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261003_0012"
down_revision: str | None = "20261002_0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TIMESTAMP = sa.DateTime(timezone=True)
SCAN_STATUSES = ("PENDING_SCAN", "CLEAN", "INFECTED")

# The V1 transitions that submit a deliverable, by research type.
V1_SUBMISSION_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "BSC_PROJECT": ("SUBMIT_DRAFT", "SUBMIT_FINAL_VERSION", "SUBMIT_CORRECTIONS"),
    "MASTERS_THESIS": ("SUBMIT_DISSERTATION", "SUBMIT_CORRECTIONS"),
    "FACULTY_RESEARCH": ("SUBMIT_OUTPUT", "SUBMIT_CORRECTIONS"),
}

IMMUTABLE = (
    ("submission_versions_immutable", "submission_versions", "submission versions"),
    ("submission_bindings_immutable", "submission_bindings", "submission bindings"),
    (
        "workflow_transition_evidence_immutable",
        "workflow_transition_evidence",
        "workflow transition evidence",
    ),
)
# A scan result is recorded once: PENDING_SCAN becomes CLEAN or INFECTED, then nothing.
SCAN_ONCE = """
IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'submission version scans are never deleted';
END IF;
IF OLD.status <> 'PENDING_SCAN' OR NEW.status NOT IN ('CLEAN', 'INFECTED')
    OR NEW.submission_version_id <> OLD.submission_version_id THEN
    RAISE EXCEPTION 'a submission version scan result is recorded once';
END IF;
RETURN NEW;
"""


def upgrade() -> None:
    op.create_table(
        "submission_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("submission_id", sa.Uuid(), sa.ForeignKey("submissions.id"), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("storage_id", sa.String(32), nullable=False, unique=True),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("media_type", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("uploaded_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("uploaded_at", TIMESTAMP, nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.UniqueConstraint("submission_id", "version_number"),
        sa.UniqueConstraint("submission_id", "sha256"),
        sa.UniqueConstraint("uploaded_by", "idempotency_key"),
        sa.CheckConstraint("version_number >= 1", name="version_number"),
        sa.CheckConstraint("size_bytes > 0", name="size_bytes"),
        sa.CheckConstraint("length(sha256) = 64", name="sha256"),
        sa.CheckConstraint("length(storage_id) = 32", name="storage_id"),
    )
    op.create_index(
        "ix_submission_versions_uploader_time",
        "submission_versions",
        ["uploaded_by", "uploaded_at"],
    )
    op.create_table(
        "submission_version_scans",
        sa.Column(
            "submission_version_id",
            sa.Uuid(),
            sa.ForeignKey("submission_versions.id"),
            primary_key=True,
        ),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("scanner", sa.String(40)),
        sa.Column("scanner_version", sa.String(200)),
        sa.Column("finding", sa.String(200)),
        sa.Column("scanned_at", TIMESTAMP),
        sa.CheckConstraint(f"status IN {SCAN_STATUSES!r}", name="status"),
        sa.CheckConstraint(
            "(status = 'PENDING_SCAN' AND scanned_at IS NULL)"
            " OR (status <> 'PENDING_SCAN' AND scanned_at IS NOT NULL AND scanner IS NOT NULL)",
            name="result",
        ),
    )
    op.create_table(
        "submission_bindings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "research_work_id", sa.Uuid(), sa.ForeignKey("research_works.id"), nullable=False
        ),
        sa.Column("submission_id", sa.Uuid(), sa.ForeignKey("submissions.id"), nullable=False),
        sa.Column(
            "submission_version_id",
            sa.Uuid(),
            sa.ForeignKey("submission_versions.id"),
            nullable=False,
        ),
        sa.Column("workflow_revision", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(60), nullable=False),
        sa.Column("bound_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("bound_at", TIMESTAMP, nullable=False),
        sa.UniqueConstraint("research_work_id", "workflow_revision"),
    )
    op.create_table(
        "workflow_transition_evidence",
        sa.Column("transition_id", sa.Uuid(), primary_key=True),
        sa.Column("template_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["template_id", "transition_id"],
            ["workflow_transitions.template_id", "workflow_transitions.id"],
            name="fk_workflow_transition_evidence_transition",
        ),
    )

    connection = op.get_bind()
    evidence = sa.table(
        "workflow_transition_evidence",
        sa.column("transition_id", sa.Uuid()),
        sa.column("template_id", sa.Uuid()),
    )
    for research_type, actions in V1_SUBMISSION_TRANSITIONS.items():
        rows = connection.execute(
            sa.text(
                "SELECT t.id, t.template_id, t.code FROM workflow_transitions t"
                " JOIN workflow_templates w ON w.id = t.template_id"
                " WHERE w.research_type = :type AND w.version = 1"
            )
            .bindparams(sa.bindparam("type", research_type))
            .columns(
                sa.column("id", sa.Uuid()),
                sa.column("template_id", sa.Uuid()),
                sa.column("code", sa.String()),
            )
        ).all()
        found = {code: (transition_id, template_id) for transition_id, template_id, code in rows}
        missing = [action for action in actions if action not in found]
        if missing:
            raise RuntimeError(f"{research_type} v1 has no transitions {missing}")
        connection.execute(
            evidence.insert(),
            [
                {"transition_id": found[action][0], "template_id": found[action][1]}
                for action in actions
            ],
        )

    if connection.dialect.name == "postgresql":
        for name, table, label in IMMUTABLE:
            op.execute(
                f"CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$"
                f" BEGIN RAISE EXCEPTION '{label} are immutable'; END; $$"
            )
            op.execute(
                f"CREATE TRIGGER {name} BEFORE UPDATE OR DELETE ON {table}"
                f" FOR EACH ROW EXECUTE FUNCTION {name}()"
            )
        op.execute(
            "CREATE FUNCTION submission_version_scans_once() RETURNS trigger"
            f" LANGUAGE plpgsql AS $$ BEGIN {SCAN_ONCE} END; $$"
        )
        op.execute(
            "CREATE TRIGGER submission_version_scans_once BEFORE UPDATE OR DELETE"
            " ON submission_version_scans FOR EACH ROW"
            " EXECUTE FUNCTION submission_version_scans_once()"
        )


def downgrade() -> None:
    connection = op.get_bind()
    # Versions are submitted evidence: never discard them silently.
    versions = connection.execute(sa.text("SELECT count(*) FROM submission_versions")).scalar_one()
    if versions:
        raise RuntimeError(f"Refusing to downgrade: {versions} submission versions would be lost.")
    if connection.dialect.name == "postgresql":
        op.execute("DROP TRIGGER submission_version_scans_once ON submission_version_scans")
        op.execute("DROP FUNCTION submission_version_scans_once()")
        for name, table, _label in reversed(IMMUTABLE):
            op.execute(f"DROP TRIGGER {name} ON {table}")
            op.execute(f"DROP FUNCTION {name}()")
    op.drop_table("workflow_transition_evidence")
    op.drop_table("submission_bindings")
    op.drop_table("submission_version_scans")
    op.drop_index("ix_submission_versions_uploader_time", table_name="submission_versions")
    op.drop_table("submission_versions")
