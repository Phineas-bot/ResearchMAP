"""Versioned workflow templates and one pinned workflow per ResearchWork.

Seeds the V1 templates from docs/product/v1-implementation-policies.md, section 1.2, as
active version 1, and attaches exactly one workflow at ACTIVE_RESEARCH to every existing
ResearchWork.

Revision ID: 20260929_0008
Revises: 20260928_0007
Create Date: 2026-09-29
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import sqlalchemy as sa
from alembic import op

revision: str = "20260929_0008"
down_revision: str | None = "20260928_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

POLICY_VERSION = "v1-implementation-policies@2026-09-21"
RESEARCH_TYPES = "research_type IN ('BSC_PROJECT', 'MASTERS_THESIS', 'FACULTY_RESEARCH')"
WORKFLOW_ROLES = (
    "('owner', 'supervisor', 'examiner', 'department_coordinator', 'faculty_administrator',"
    " 'research_administrator')"
)
HISTORY_ENTRY = (
    "(revision = 0 AND transition_id IS NULL AND from_stage_id IS NULL"
    " AND idempotency_key IS NULL)"
    " OR (revision > 0 AND transition_id IS NOT NULL AND from_stage_id IS NOT NULL"
    " AND idempotency_key IS NOT NULL)"
)

# (code, name, responsible, ResearchWork status at this stage)
Stage = tuple[str, str, str | None, str]
# (code, label, from stage, to stage, comment required)
Transition = tuple[str, str, str, str, bool]

ACTIVE_RESEARCH: Stage = ("ACTIVE_RESEARCH", "Active research", "owner", "active")
CORRECTIONS: Stage = ("CORRECTIONS", "Corrections", "owner", "active")
COMPLETED: Stage = ("COMPLETED", "Completed", "research_administrator", "completed")
ARCHIVED: Stage = ("ARCHIVED", "Archived", None, "archived")
ARCHIVE: Transition = ("ARCHIVE", "Archive", "COMPLETED", "ARCHIVED", False)

V1_TEMPLATES: tuple[tuple[str, str, tuple[Stage, ...], tuple[Transition, ...]], ...] = (
    (
        "BSC_PROJECT",
        "BSc project workflow",
        (
            ACTIVE_RESEARCH,
            ("DRAFT_SUBMISSION", "Draft submission", "owner", "active"),
            ("SUPERVISOR_REVIEW", "Supervisor review", "supervisor", "active"),
            CORRECTIONS,
            ("FINAL_SUBMISSION", "Final submission", "owner", "active"),
            ("FINAL_REVIEW", "Final review", "faculty_administrator", "active"),
            COMPLETED,
            ARCHIVED,
        ),
        (
            (
                "START_DRAFT_SUBMISSION",
                "Start draft submission",
                "ACTIVE_RESEARCH",
                "DRAFT_SUBMISSION",
                False,
            ),
            ("SUBMIT_DRAFT", "Submit draft", "DRAFT_SUBMISSION", "SUPERVISOR_REVIEW", False),
            (
                "REQUEST_SUPERVISOR_CORRECTIONS",
                "Request corrections",
                "SUPERVISOR_REVIEW",
                "CORRECTIONS",
                True,
            ),
            (
                "RECOMMEND_FINAL_SUBMISSION",
                "Recommend final submission",
                "SUPERVISOR_REVIEW",
                "FINAL_SUBMISSION",
                False,
            ),
            ("SUBMIT_CORRECTIONS", "Submit corrections", "CORRECTIONS", "SUPERVISOR_REVIEW", False),
            (
                "SUBMIT_FINAL_VERSION",
                "Submit final version",
                "FINAL_SUBMISSION",
                "FINAL_REVIEW",
                False,
            ),
            ("GIVE_FINAL_APPROVAL", "Give final approval", "FINAL_REVIEW", "COMPLETED", False),
            (
                "REQUEST_FINAL_CORRECTIONS",
                "Request corrections",
                "FINAL_REVIEW",
                "CORRECTIONS",
                True,
            ),
            ARCHIVE,
        ),
    ),
    (
        "MASTERS_THESIS",
        "Master's thesis workflow",
        (
            ACTIVE_RESEARCH,
            ("PROGRESS_REVIEW", "Progress review", "department_coordinator", "active"),
            ("DISSERTATION_SUBMISSION", "Dissertation submission", "owner", "active"),
            ("EXAMINER_REVIEW", "Examiner review", "examiner", "active"),
            CORRECTIONS,
            ("FINAL_APPROVAL", "Final approval", "faculty_administrator", "active"),
            COMPLETED,
            ARCHIVED,
        ),
        (
            (
                "REQUEST_PROGRESS_REVIEW",
                "Request progress review",
                "ACTIVE_RESEARCH",
                "PROGRESS_REVIEW",
                False,
            ),
            (
                "APPROVE_PROGRESSION",
                "Approve progression",
                "PROGRESS_REVIEW",
                "DISSERTATION_SUBMISSION",
                False,
            ),
            ("CONTINUE_RESEARCH", "Continue research", "PROGRESS_REVIEW", "ACTIVE_RESEARCH", True),
            (
                "SUBMIT_DISSERTATION",
                "Submit dissertation",
                "DISSERTATION_SUBMISSION",
                "EXAMINER_REVIEW",
                False,
            ),
            (
                "REQUEST_EXAMINER_CORRECTIONS",
                "Request corrections",
                "EXAMINER_REVIEW",
                "CORRECTIONS",
                True,
            ),
            (
                "RECOMMEND_APPROVAL",
                "Recommend approval",
                "EXAMINER_REVIEW",
                "FINAL_APPROVAL",
                False,
            ),
            ("SUBMIT_CORRECTIONS", "Submit corrections", "CORRECTIONS", "EXAMINER_REVIEW", False),
            ("GIVE_FINAL_APPROVAL", "Give final approval", "FINAL_APPROVAL", "COMPLETED", False),
            (
                "REQUEST_FINAL_CORRECTIONS",
                "Request corrections",
                "FINAL_APPROVAL",
                "CORRECTIONS",
                True,
            ),
            ARCHIVE,
        ),
    ),
    (
        "FACULTY_RESEARCH",
        "Faculty research workflow",
        (
            ACTIVE_RESEARCH,
            ("OUTPUT_SUBMISSION", "Output submission", "owner", "active"),
            ("FACULTY_REVIEW", "Faculty review", "faculty_administrator", "active"),
            CORRECTIONS,
            COMPLETED,
            ARCHIVED,
        ),
        (
            (
                "START_OUTPUT_SUBMISSION",
                "Start output submission",
                "ACTIVE_RESEARCH",
                "OUTPUT_SUBMISSION",
                False,
            ),
            ("SUBMIT_OUTPUT", "Submit output", "OUTPUT_SUBMISSION", "FACULTY_REVIEW", False),
            ("APPROVE", "Approve", "FACULTY_REVIEW", "COMPLETED", False),
            (
                "REQUEST_FACULTY_CORRECTIONS",
                "Request corrections",
                "FACULTY_REVIEW",
                "CORRECTIONS",
                True,
            ),
            ("SUBMIT_CORRECTIONS", "Submit corrections", "CORRECTIONS", "FACULTY_REVIEW", False),
            ARCHIVE,
        ),
    ),
)


def _id(*parts: str) -> UUID:
    """Stable identifiers, so every database seeds the same V1 rows."""
    return uuid5(NAMESPACE_URL, "researchmap:workflow:" + ":".join(parts))


def _stage_fk(name: str, column: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["template_id", column],
        ["workflow_stages.template_id", "workflow_stages.id"],
        name=name,
    )


def _create_tables() -> None:
    op.create_table(
        "workflow_templates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("research_type", sa.String(30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("policy_version", sa.String(80), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("retired_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("research_type", "version"),
        sa.CheckConstraint(RESEARCH_TYPES, name="research_type"),
        sa.CheckConstraint("version >= 1", name="version"),
        sa.CheckConstraint("status IN ('active', 'retired')", name="status"),
        sa.CheckConstraint("(status = 'retired') = (retired_at IS NOT NULL)", name="retirement"),
    )
    op.create_index(
        "uq_workflow_templates_active",
        "workflow_templates",
        ["research_type"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
        sqlite_where=sa.text("status = 'active'"),
    )
    op.create_table(
        "workflow_stages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("template_id", sa.Uuid(), sa.ForeignKey("workflow_templates.id"), nullable=False),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("responsible", sa.String(40)),
        sa.Column("work_status", sa.String(20), nullable=False),
        sa.UniqueConstraint("template_id", "code"),
        sa.UniqueConstraint("template_id", "sequence"),
        sa.UniqueConstraint("template_id", "id"),
        sa.CheckConstraint(
            f"responsible IS NULL OR responsible IN {WORKFLOW_ROLES}", name="responsible"
        ),
        sa.CheckConstraint(
            "work_status IN ('active', 'completed', 'archived')", name="work_status"
        ),
        sa.CheckConstraint("sequence >= 1", name="sequence"),
    )
    op.create_table(
        "workflow_transitions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("template_id", sa.Uuid(), sa.ForeignKey("workflow_templates.id"), nullable=False),
        sa.Column("code", sa.String(60), nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("from_stage_id", sa.Uuid(), nullable=False),
        sa.Column("to_stage_id", sa.Uuid(), nullable=False),
        sa.Column("comment_required", sa.Boolean(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.UniqueConstraint("template_id", "code"),
        sa.UniqueConstraint("template_id", "id"),
        _stage_fk("fk_workflow_transitions_from_stage", "from_stage_id"),
        _stage_fk("fk_workflow_transitions_to_stage", "to_stage_id"),
    )
    op.create_table(
        "workflow_instances",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "research_work_id", sa.Uuid(), sa.ForeignKey("research_works.id"), nullable=False
        ),
        sa.Column("template_id", sa.Uuid(), sa.ForeignKey("workflow_templates.id"), nullable=False),
        sa.Column("current_stage_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("research_work_id"),
        sa.UniqueConstraint("id", "template_id"),
        sa.CheckConstraint("revision >= 0", name="revision"),
        _stage_fk("fk_workflow_instances_current_stage", "current_stage_id"),
    )
    op.create_table(
        "workflow_history",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("instance_id", sa.Uuid(), nullable=False),
        sa.Column("template_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("transition_id", sa.Uuid()),
        sa.Column("from_stage_id", sa.Uuid()),
        sa.Column("to_stage_id", sa.Uuid(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("actor_role", sa.String(50)),
        sa.Column("comment", sa.Text()),
        sa.Column("idempotency_key", sa.String(100)),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("instance_id", "revision"),
        sa.CheckConstraint("revision >= 0", name="revision"),
        sa.CheckConstraint(HISTORY_ENTRY, name="entry"),
        sa.CheckConstraint("comment IS NULL OR length(comment) BETWEEN 1 AND 2000", name="comment"),
        sa.ForeignKeyConstraint(
            ["instance_id", "template_id"],
            ["workflow_instances.id", "workflow_instances.template_id"],
            name="fk_workflow_history_instance",
        ),
        sa.ForeignKeyConstraint(
            ["template_id", "transition_id"],
            ["workflow_transitions.template_id", "workflow_transitions.id"],
            name="fk_workflow_history_transition",
        ),
        _stage_fk("fk_workflow_history_from_stage", "from_stage_id"),
        _stage_fk("fk_workflow_history_to_stage", "to_stage_id"),
    )
    op.create_index(
        "uq_workflow_history_idempotency",
        "workflow_history",
        ["actor_user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
        sqlite_where=sa.text("idempotency_key IS NOT NULL"),
    )


def _seed_templates(connection: sa.Connection, now: datetime) -> None:
    templates = sa.table(
        "workflow_templates",
        sa.column("id", sa.Uuid()),
        sa.column("research_type", sa.String()),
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
    for research_type, name, stage_rows, transition_rows in V1_TEMPLATES:
        template_id = _id(research_type, "1")
        connection.execute(
            templates.insert().values(
                id=template_id,
                research_type=research_type,
                version=1,
                name=name,
                status="active",
                policy_version=POLICY_VERSION,
                activated_at=now,
            )
        )
        connection.execute(
            stages.insert(),
            [
                {
                    "id": _id(research_type, "1", "stage", code),
                    "template_id": template_id,
                    "code": code,
                    "name": stage_name,
                    "sequence": sequence,
                    "responsible": responsible,
                    "work_status": work_status,
                }
                for sequence, (code, stage_name, responsible, work_status) in enumerate(
                    stage_rows, start=1
                )
            ],
        )
        connection.execute(
            transitions.insert(),
            [
                {
                    "id": _id(research_type, "1", "transition", code),
                    "template_id": template_id,
                    "code": code,
                    "label": label,
                    "from_stage_id": _id(research_type, "1", "stage", source),
                    "to_stage_id": _id(research_type, "1", "stage", target),
                    "comment_required": comment_required,
                    "sequence": sequence,
                }
                for sequence, (code, label, source, target, comment_required) in enumerate(
                    transition_rows, start=1
                )
            ],
        )


def _attach_workflows(connection: sa.Connection) -> None:
    """Give every existing ResearchWork its one workflow, pinned to version 1."""
    works = connection.execute(
        sa.text(
            "SELECT w.id, w.research_type, w.created_by, w.created_at, d.actor_role"
            " FROM research_works w"
            " LEFT JOIN proposal_decisions d ON d.id = w.decision_id"
        )
    ).all()
    for work_id, research_type, created_by, created_at, actor_role in works:
        template_id = _id(research_type, "1")
        stage_id = _id(research_type, "1", "stage", "ACTIVE_RESEARCH")
        instance_id = uuid4()
        connection.execute(
            sa.text(
                "INSERT INTO workflow_instances"
                " (id, research_work_id, template_id, current_stage_id, revision,"
                " started_at, updated_at)"
                " VALUES (:id, :work, :template, :stage, 0, :at, :at)"
            ).bindparams(
                sa.bindparam("id", type_=sa.Uuid()),
                sa.bindparam("work", type_=sa.Uuid()),
                sa.bindparam("template", type_=sa.Uuid()),
                sa.bindparam("stage", type_=sa.Uuid()),
                sa.bindparam("at", type_=sa.DateTime(timezone=True)),
            ),
            {
                "id": instance_id,
                "work": work_id,
                "template": template_id,
                "stage": stage_id,
                "at": created_at,
            },
        )
        connection.execute(
            sa.text(
                "INSERT INTO workflow_history"
                " (id, instance_id, template_id, revision, to_stage_id, actor_user_id,"
                " actor_role, occurred_at)"
                " VALUES (:id, :instance, :template, 0, :stage, :actor, :role, :at)"
            ).bindparams(
                sa.bindparam("id", type_=sa.Uuid()),
                sa.bindparam("instance", type_=sa.Uuid()),
                sa.bindparam("template", type_=sa.Uuid()),
                sa.bindparam("stage", type_=sa.Uuid()),
                sa.bindparam("actor", type_=sa.Uuid()),
                sa.bindparam("at", type_=sa.DateTime(timezone=True)),
            ),
            {
                "id": uuid4(),
                "instance": instance_id,
                "template": template_id,
                "stage": stage_id,
                "actor": created_by,
                "role": actor_role,
                "at": created_at,
            },
        )


TRIGGERS = (
    # Retiring is the only change a template version accepts.
    (
        "workflow_templates_retire_only",
        "workflow_templates",
        "BEFORE UPDATE OR DELETE",
        """
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'workflow template versions are never deleted';
        END IF;
        IF NEW.id IS DISTINCT FROM OLD.id
            OR NEW.research_type IS DISTINCT FROM OLD.research_type
            OR NEW.version IS DISTINCT FROM OLD.version
            OR NEW.name IS DISTINCT FROM OLD.name
            OR NEW.policy_version IS DISTINCT FROM OLD.policy_version
            OR NEW.activated_at IS DISTINCT FROM OLD.activated_at
            OR (OLD.status = 'retired' AND (NEW.status IS DISTINCT FROM OLD.status
                OR NEW.retired_at IS DISTINCT FROM OLD.retired_at)) THEN
            RAISE EXCEPTION 'workflow template versions are immutable; only retiring is allowed';
        END IF;
        RETURN NEW;
        """,
    ),
    # Stages and transitions never change, and none are added once a workflow uses them.
    (
        "workflow_stages_immutable",
        "workflow_stages",
        "BEFORE INSERT OR UPDATE OR DELETE",
        """
        IF TG_OP <> 'INSERT' THEN
            RAISE EXCEPTION 'workflow stages are immutable';
        END IF;
        IF EXISTS (SELECT 1 FROM workflow_instances WHERE template_id = NEW.template_id) THEN
            RAISE EXCEPTION 'workflow template versions are immutable once used';
        END IF;
        RETURN NEW;
        """,
    ),
    (
        "workflow_transitions_immutable",
        "workflow_transitions",
        "BEFORE INSERT OR UPDATE OR DELETE",
        """
        IF TG_OP <> 'INSERT' THEN
            RAISE EXCEPTION 'workflow transitions are immutable';
        END IF;
        IF EXISTS (SELECT 1 FROM workflow_instances WHERE template_id = NEW.template_id) THEN
            RAISE EXCEPTION 'workflow template versions are immutable once used';
        END IF;
        RETURN NEW;
        """,
    ),
    # A workflow keeps its ResearchWork and template version; each change is one transition.
    (
        "workflow_instances_pinned",
        "workflow_instances",
        "BEFORE UPDATE OR DELETE",
        """
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'workflow instances are never deleted';
        END IF;
        IF NEW.id IS DISTINCT FROM OLD.id
            OR NEW.research_work_id IS DISTINCT FROM OLD.research_work_id
            OR NEW.template_id IS DISTINCT FROM OLD.template_id
            OR NEW.started_at IS DISTINCT FROM OLD.started_at THEN
            RAISE EXCEPTION 'workflow instances stay pinned to their ResearchWork and template';
        END IF;
        IF NEW.revision <> OLD.revision + 1 THEN
            RAISE EXCEPTION 'workflow instances advance one revision per transition';
        END IF;
        RETURN NEW;
        """,
    ),
    (
        "workflow_history_append_only",
        "workflow_history",
        "BEFORE UPDATE OR DELETE",
        """
        RAISE EXCEPTION 'workflow_history is append-only';
        """,
    ),
)


def upgrade() -> None:
    connection = op.get_bind()
    _create_tables()
    _seed_templates(connection, datetime.now(UTC))
    _attach_workflows(connection)
    if connection.dialect.name == "postgresql":
        for name, table, events, body in TRIGGERS:
            op.execute(
                f"CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$"
                f" BEGIN {body} END; $$"
            )
            op.execute(
                f"CREATE TRIGGER {name} {events} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()"
            )


def downgrade() -> None:
    connection = op.get_bind()
    # Workflow history is an academic record: never discard transitions silently.
    performed = connection.execute(
        sa.text("SELECT count(*) FROM workflow_history WHERE revision > 0")
    ).scalar_one()
    if performed:
        raise RuntimeError(
            f"Refusing to downgrade: {performed} workflow transitions would be lost."
        )
    if connection.dialect.name == "postgresql":
        for name, table, _events, _body in reversed(TRIGGERS):
            op.execute(f"DROP TRIGGER {name} ON {table}")
            op.execute(f"DROP FUNCTION {name}()")
    op.drop_index("uq_workflow_history_idempotency", table_name="workflow_history")
    op.drop_table("workflow_history")
    op.drop_table("workflow_instances")
    op.drop_table("workflow_transitions")
    op.drop_table("workflow_stages")
    op.drop_index("uq_workflow_templates_active", table_name="workflow_templates")
    op.drop_table("workflow_templates")
