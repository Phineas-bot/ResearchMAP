"""ResearchWork teams: participants, supervisor and examiner assignments, team commands.

Records the owner of every existing ResearchWork as its lead researcher.

Revision ID: 20260930_0009
Revises: 20260929_0008
Create Date: 2026-09-30
"""

from collections.abc import Sequence
from uuid import uuid4

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "20260930_0009"
down_revision: str | None = "20260929_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TEAM_REVISION_CHECK = "ck_research_works_team_revision"
END_FIELDS = (
    "(ended_at IS NULL AND ended_by IS NULL AND end_reason IS NULL)"
    " OR (ended_at IS NOT NULL AND ended_by IS NOT NULL"
    " AND length(end_reason) BETWEEN 10 AND 2000)"
)

# Only the end fields change, once; rows are never deleted.
END_ONCE = """
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION '% rows are never deleted', TG_TABLE_NAME;
    END IF;
    IF OLD.ended_at IS NOT NULL THEN
        RAISE EXCEPTION '% rows are ended only once', TG_TABLE_NAME;
    END IF;
    IF (to_jsonb(NEW) - 'ended_at' - 'ended_by' - 'end_reason')
        IS DISTINCT FROM (to_jsonb(OLD) - 'ended_at' - 'ended_by' - 'end_reason') THEN
        RAISE EXCEPTION 'only the end of a % row can be recorded', TG_TABLE_NAME;
    END IF;
    RETURN NEW;
"""

TRIGGERS = (
    (
        "research_participants_end_once",
        "research_participants",
        "BEFORE UPDATE OR DELETE",
        END_ONCE,
    ),
    ("work_assignments_end_once", "work_assignments", "BEFORE UPDATE OR DELETE", END_ONCE),
    (
        "team_commands_append_only",
        "team_commands",
        "BEFORE UPDATE OR DELETE",
        "RAISE EXCEPTION 'team_commands is append-only';",
    ),
)


def _active_index(name: str, table: str, columns: list[str], where: str) -> None:
    op.create_index(
        name,
        table,
        columns,
        unique=True,
        postgresql_where=sa.text(where),
        sqlite_where=sa.text(where),
    )


def upgrade() -> None:
    connection = op.get_bind()
    with op.batch_alter_table("research_works") as batch:
        batch.add_column(
            sa.Column("team_revision", sa.Integer(), nullable=False, server_default=sa.text("0"))
        )
        batch.create_check_constraint(op.f(TEAM_REVISION_CHECK), "team_revision >= 0")

    op.create_table(
        "research_participants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "research_work_id", sa.Uuid(), sa.ForeignKey("research_works.id"), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("contribution_role", sa.String(20), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("added_by", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("ended_by", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("end_reason", sa.Text()),
        sa.CheckConstraint(
            "contribution_role IN ('lead', 'co_researcher')", name="contribution_role"
        ),
        sa.CheckConstraint(END_FIELDS, name="end_fields"),
        sa.CheckConstraint(
            "contribution_role <> 'lead' OR (added_by IS NULL AND ended_at IS NULL)", name="lead"
        ),
    )
    _active_index(
        "uq_research_participants_active",
        "research_participants",
        ["research_work_id", "user_id"],
        "ended_at IS NULL",
    )
    _active_index(
        "uq_research_participants_lead",
        "research_participants",
        ["research_work_id"],
        "contribution_role = 'lead'",
    )
    op.create_table(
        "work_assignments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "research_work_id", sa.Uuid(), sa.ForeignKey("research_works.id"), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("assigned_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("replaces_id", sa.Uuid(), sa.ForeignKey("work_assignments.id")),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("ended_by", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("end_reason", sa.Text()),
        sa.CheckConstraint("role IN ('supervisor', 'examiner')", name="role"),
        sa.CheckConstraint(END_FIELDS, name="end_fields"),
    )
    _active_index(
        "uq_work_assignments_active_role",
        "work_assignments",
        ["research_work_id", "role"],
        "ended_at IS NULL",
    )
    _active_index(
        "uq_work_assignments_active_person",
        "work_assignments",
        ["research_work_id", "user_id"],
        "ended_at IS NULL",
    )
    op.create_table(
        "team_commands",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "research_work_id", sa.Uuid(), sa.ForeignKey("research_works.id"), nullable=False
        ),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("command", sa.String(40), nullable=False),
        sa.Column("payload", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("base_revision", sa.Integer(), nullable=False),
        sa.Column("result_id", sa.Uuid(), nullable=False),
        sa.Column("replaced_id", sa.Uuid()),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("actor_user_id", "idempotency_key"),
        sa.CheckConstraint(
            "command IN ('assign', 'end_assignment', 'add_participant', 'end_participant')",
            name="command",
        ),
    )

    # Every existing ResearchWork's owner is its lead researcher from the start.
    works = connection.execute(
        sa.text("SELECT id, owner_user_id, created_at FROM research_works")
    ).all()
    participants = sa.table(
        "research_participants",
        sa.column("id", sa.Uuid()),
        sa.column("research_work_id", sa.Uuid()),
        sa.column("user_id", sa.Uuid()),
        sa.column("contribution_role", sa.String()),
        sa.column("started_at", sa.DateTime(timezone=True)),
    )
    if works:
        connection.execute(
            participants.insert(),
            [
                {
                    "id": uuid4(),
                    "research_work_id": work_id,
                    "user_id": owner,
                    "contribution_role": "lead",
                    "started_at": created_at,
                }
                for work_id, owner, created_at in works
            ],
        )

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
    # Team history is an academic record: never discard assignments or co-researchers.
    recorded = connection.execute(
        sa.text(
            "SELECT (SELECT count(*) FROM work_assignments)"
            " + (SELECT count(*) FROM research_participants WHERE contribution_role <> 'lead')"
        )
    ).scalar_one()
    if recorded:
        raise RuntimeError(f"Refusing to downgrade: {recorded} team records would be lost.")
    if connection.dialect.name == "postgresql":
        for name, table, _events, _body in reversed(TRIGGERS):
            op.execute(f"DROP TRIGGER {name} ON {table}")
            op.execute(f"DROP FUNCTION {name}()")
    op.drop_table("team_commands")
    op.drop_index("uq_work_assignments_active_person", table_name="work_assignments")
    op.drop_index("uq_work_assignments_active_role", table_name="work_assignments")
    op.drop_table("work_assignments")
    op.drop_index("uq_research_participants_lead", table_name="research_participants")
    op.drop_index("uq_research_participants_active", table_name="research_participants")
    op.drop_table("research_participants")
    with op.batch_alter_table("research_works") as batch:
        batch.drop_constraint(op.f(TEAM_REVISION_CHECK), type_="check")
        batch.drop_column("team_revision")
