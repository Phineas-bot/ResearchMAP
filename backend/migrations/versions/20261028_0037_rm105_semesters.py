"""Semesters of academic years, chosen on proposals and inherited by works (RM-105).

- ``semesters``: Fall, Spring and Summer within an academic year, at most one of each,
  with dates the research administrator sets; deactivated, never deleted.
- ``research_proposals.semester_id`` and ``research_works.semester_id``: nullable, so
  records made before semesters keep working ("No semester" in every filter) until a
  research administrator assigns them with the guarded backfill command.

The downgrade drops the columns and the table; proposals and works lose their semester.

Revision ID: 20261028_0037
Revises: 20261027_0036
"""

import sqlalchemy as sa
from alembic import op

revision = "20261028_0037"
down_revision = "20261027_0036"
branch_labels = None
depends_on = None

_TIMESTAMP = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "semesters",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("academic_period_id", sa.Uuid(), nullable=False),
        sa.Column("term", sa.String(10), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", _TIMESTAMP, nullable=False),
        sa.CheckConstraint("term IN ('FALL', 'SPRING', 'SUMMER')", name=op.f("ck_semesters_term")),
        sa.CheckConstraint("ends_on > starts_on", name=op.f("ck_semesters_date_range")),
        sa.CheckConstraint("status IN ('active', 'inactive')", name=op.f("ck_semesters_status")),
        sa.ForeignKeyConstraint(
            ["academic_period_id"],
            ["academic_periods.id"],
            name=op.f("fk_semesters_academic_period_id_academic_periods"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_semesters")),
        sa.UniqueConstraint(
            "academic_period_id", "term", name=op.f("uq_semesters_academic_period_id_term")
        ),
    )
    for table in ("research_proposals", "research_works"):
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("semester_id", sa.Uuid()))
            batch.create_foreign_key(
                op.f(f"fk_{table}_semester_id_semesters"), "semesters", ["semester_id"], ["id"]
            )
            batch.create_index(op.f(f"ix_{table}_semester_id"), ["semester_id"])


def downgrade() -> None:
    for table in ("research_works", "research_proposals"):
        with op.batch_alter_table(table) as batch:
            batch.drop_index(op.f(f"ix_{table}_semester_id"))
            batch.drop_constraint(op.f(f"fk_{table}_semester_id_semesters"), type_="foreignkey")
            batch.drop_column("semester_id")
    op.drop_table("semesters")
