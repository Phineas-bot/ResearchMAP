"""Research outputs and workflow-linked submission requirements.

Defines the V1 submission requirements for each version-1 workflow template, pinned to
that template version, and creates the submissions of every existing ResearchWork.

Revision ID: 20261001_0010
Revises: 20260930_0009
Create Date: 2026-10-01
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import sqlalchemy as sa
from alembic import op

revision: str = "20261001_0010"
down_revision: str | None = "20260930_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OUTPUT_TYPES = (
    "THESIS",
    "DISSERTATION",
    "ARTICLE",
    "DATASET",
    "SOFTWARE",
    "POSTER",
    "PRESENTATION",
)

# research type -> [(requirement code, label, stage, [(review stage, correction action)])]
V1_REQUIREMENTS: dict[str, list[tuple[str, str, str, list[tuple[str, str]]]]] = {
    "BSC_PROJECT": [
        (
            "DRAFT_REPORT",
            "Draft report",
            "DRAFT_SUBMISSION",
            [("SUPERVISOR_REVIEW", "REQUEST_SUPERVISOR_CORRECTIONS")],
        ),
        (
            "FINAL_REPORT",
            "Final report",
            "FINAL_SUBMISSION",
            [("FINAL_REVIEW", "REQUEST_FINAL_CORRECTIONS")],
        ),
    ],
    "MASTERS_THESIS": [
        (
            "MASTER_THESIS",
            "Master's thesis",
            "DISSERTATION_SUBMISSION",
            [
                ("EXAMINER_REVIEW", "REQUEST_EXAMINER_CORRECTIONS"),
                ("FINAL_APPROVAL", "REQUEST_FINAL_CORRECTIONS"),
            ],
        ),
    ],
    "FACULTY_RESEARCH": [
        (
            "RESEARCH_OUTPUT",
            "Research output",
            "OUTPUT_SUBMISSION",
            [("FACULTY_REVIEW", "REQUEST_FACULTY_CORRECTIONS")],
        ),
    ],
}

TRIGGERS = (
    (
        "submission_requirements_immutable",
        "submission_requirements",
        "RAISE EXCEPTION 'submission requirement definitions are immutable';",
    ),
    (
        "requirement_corrections_immutable",
        "requirement_corrections",
        "RAISE EXCEPTION 'submission requirement definitions are immutable';",
    ),
    (
        "submissions_kept",
        "submissions",
        "RAISE EXCEPTION 'submissions are never changed or deleted';",
    ),
)
OUTPUT_PROVENANCE = """
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'research outputs are never deleted';
    END IF;
    IF NEW.research_work_id IS DISTINCT FROM OLD.research_work_id
        OR NEW.created_by IS DISTINCT FROM OLD.created_by
        OR NEW.created_at IS DISTINCT FROM OLD.created_at
        OR NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key THEN
        RAISE EXCEPTION 'research output provenance is immutable';
    END IF;
    RETURN NEW;
"""


def _id(*parts: str) -> UUID:
    return uuid5(NAMESPACE_URL, "researchmap:submission-requirement:" + ":".join(parts))


def upgrade() -> None:
    connection = op.get_bind()
    op.create_table(
        "submission_requirements",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("template_id", sa.Uuid(), sa.ForeignKey("workflow_templates.id"), nullable=False),
        sa.Column("stage_code", sa.String(40), nullable=False),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.UniqueConstraint("template_id", "code"),
        sa.UniqueConstraint("template_id", "stage_code"),
        sa.UniqueConstraint("template_id", "sequence"),
        sa.CheckConstraint("sequence >= 1", name="sequence"),
    )
    op.create_table(
        "requirement_corrections",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("template_id", sa.Uuid(), sa.ForeignKey("workflow_templates.id"), nullable=False),
        sa.Column("review_stage_code", sa.String(40), nullable=False),
        sa.Column("correction_action", sa.String(60), nullable=False),
        sa.Column(
            "requirement_id",
            sa.Uuid(),
            sa.ForeignKey("submission_requirements.id"),
            nullable=False,
        ),
        sa.UniqueConstraint("template_id", "review_stage_code"),
        sa.UniqueConstraint("template_id", "correction_action"),
    )
    op.create_table(
        "submissions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "research_work_id", sa.Uuid(), sa.ForeignKey("research_works.id"), nullable=False
        ),
        sa.Column(
            "requirement_definition_id",
            sa.Uuid(),
            sa.ForeignKey("submission_requirements.id"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("research_work_id", "requirement_definition_id"),
    )
    op.create_table(
        "research_outputs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "research_work_id", sa.Uuid(), sa.ForeignKey("research_works.id"), nullable=False
        ),
        sa.Column("output_type", sa.String(20), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("created_by", "idempotency_key"),
        sa.CheckConstraint(f"output_type IN {OUTPUT_TYPES!r}", name="output_type"),
        sa.CheckConstraint("length(title) BETWEEN 1 AND 300", name="title"),
        sa.CheckConstraint(
            "description IS NULL OR length(description) BETWEEN 1 AND 2000", name="description"
        ),
    )
    op.create_index(
        "uq_research_outputs_thesis",
        "research_outputs",
        ["research_work_id"],
        unique=True,
        postgresql_where=sa.text("output_type = 'THESIS'"),
        sqlite_where=sa.text("output_type = 'THESIS'"),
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
    corrections = sa.table(
        "requirement_corrections",
        sa.column("id", sa.Uuid()),
        sa.column("template_id", sa.Uuid()),
        sa.column("review_stage_code", sa.String()),
        sa.column("correction_action", sa.String()),
        sa.column("requirement_id", sa.Uuid()),
    )
    for research_type, definitions in V1_REQUIREMENTS.items():
        template_id = connection.execute(
            sa.text("SELECT id FROM workflow_templates WHERE research_type = :type AND version = 1")
            .bindparams(sa.bindparam("type", research_type))
            .columns(sa.column("id", sa.Uuid()))
        ).scalar_one()
        for sequence, (code, label, stage, reviews) in enumerate(definitions, start=1):
            requirement_id = _id(research_type, "1", code)
            connection.execute(
                requirements.insert().values(
                    id=requirement_id,
                    template_id=template_id,
                    stage_code=stage,
                    code=code,
                    label=label,
                    sequence=sequence,
                )
            )
            for review_stage, action in reviews:
                connection.execute(
                    corrections.insert().values(
                        id=_id(research_type, "1", code, review_stage),
                        template_id=template_id,
                        review_stage_code=review_stage,
                        correction_action=action,
                        requirement_id=requirement_id,
                    )
                )

    # Every existing ResearchWork gets the submissions its pinned template requires.
    pending = connection.execute(
        sa.text(
            "SELECT i.research_work_id, r.id FROM workflow_instances i"
            " JOIN submission_requirements r ON r.template_id = i.template_id"
        ).columns(sa.column("research_work_id", sa.Uuid()), sa.column("id", sa.Uuid()))
    ).all()
    submissions = sa.table(
        "submissions",
        sa.column("id", sa.Uuid()),
        sa.column("research_work_id", sa.Uuid()),
        sa.column("requirement_definition_id", sa.Uuid()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    now = datetime.now(UTC)
    if pending:
        connection.execute(
            submissions.insert(),
            [
                {
                    "id": uuid4(),
                    "research_work_id": work_id,
                    "requirement_definition_id": requirement_id,
                    "created_at": now,
                }
                for work_id, requirement_id in pending
            ],
        )

    if connection.dialect.name == "postgresql":
        for name, table, body in TRIGGERS:
            op.execute(
                f"CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$"
                f" BEGIN {body} END; $$"
            )
            op.execute(
                f"CREATE TRIGGER {name} BEFORE UPDATE OR DELETE ON {table}"
                f" FOR EACH ROW EXECUTE FUNCTION {name}()"
            )
        op.execute(
            "CREATE FUNCTION research_outputs_keep_provenance() RETURNS trigger"
            f" LANGUAGE plpgsql AS $$ BEGIN {OUTPUT_PROVENANCE} END; $$"
        )
        op.execute(
            "CREATE TRIGGER research_outputs_keep_provenance BEFORE UPDATE OR DELETE"
            " ON research_outputs FOR EACH ROW EXECUTE FUNCTION research_outputs_keep_provenance()"
        )


def downgrade() -> None:
    connection = op.get_bind()
    # Outputs are research records: never discard them silently.
    outputs = connection.execute(sa.text("SELECT count(*) FROM research_outputs")).scalar_one()
    if outputs:
        raise RuntimeError(f"Refusing to downgrade: {outputs} research outputs would be lost.")
    if connection.dialect.name == "postgresql":
        op.execute("DROP TRIGGER research_outputs_keep_provenance ON research_outputs")
        op.execute("DROP FUNCTION research_outputs_keep_provenance()")
        for name, table, _body in reversed(TRIGGERS):
            op.execute(f"DROP TRIGGER {name} ON {table}")
            op.execute(f"DROP FUNCTION {name}()")
    op.drop_index("uq_research_outputs_thesis", table_name="research_outputs")
    op.drop_table("research_outputs")
    op.drop_table("submissions")
    op.drop_table("requirement_corrections")
    op.drop_table("submission_requirements")
