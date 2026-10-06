"""Researchers propose classifications; scoped staff verify or reject them (RM-096).

A decided classification, verified or rejected, records who decided and when; only an
unverified proposal has neither. Proposals record their proposer, and a decision may
carry a short note.

Revision ID: 20261021_0030
Revises: 20261020_0029
"""

import sqlalchemy as sa
from alembic import op

revision = "20261021_0030"
down_revision = "20261020_0029"
branch_labels = None
depends_on = None

TABLES = ("research_work_areas", "research_work_technologies")
DECIDED = "(validation_state = 'UNVERIFIED') = (validated_at IS NULL AND validated_by IS NULL)"
VERIFIED = (
    "(validation_state = 'VERIFIED') = (validated_at IS NOT NULL AND validated_by IS NOT NULL)"
)


def upgrade() -> None:
    connection = op.get_bind()
    for table in TABLES:
        undecided = connection.execute(
            sa.text(
                f"SELECT count(*) FROM {table} "
                "WHERE validation_state = 'REJECTED' AND validated_by IS NULL"
            )
        ).scalar_one()
        if undecided:
            raise RuntimeError(
                f"{table} has {undecided} rejected classifications without a decider; "
                "a decision must now record who made it. Resolve them, then upgrade again."
            )
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("proposed_by", sa.Uuid(), nullable=True))
            batch.add_column(sa.Column("decision_note", sa.String(500), nullable=True))
            batch.create_foreign_key(
                op.f(f"fk_{table}_proposed_by_users"), "users", ["proposed_by"], ["id"]
            )
            batch.drop_constraint(op.f(f"ck_{table}_verified_evidence"), type_="check")
            batch.create_check_constraint(op.f(f"ck_{table}_decision_evidence"), DECIDED)


def downgrade() -> None:
    connection = op.get_bind()
    for table in TABLES:
        owned = connection.execute(
            sa.text(
                f"SELECT count(*) FROM {table} WHERE validation_state = 'REJECTED' "
                "OR source_type = 'RESEARCHER_PROPOSAL'"
            )
        ).scalar_one()
        if owned:
            raise RuntimeError(
                f"{table} has researcher proposals or recorded rejections; the earlier "
                "schema can't hold their proposer or decider, so the downgrade stops."
            )
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(op.f(f"ck_{table}_decision_evidence"), type_="check")
            batch.create_check_constraint(op.f(f"ck_{table}_verified_evidence"), VERIFIED)
            batch.drop_constraint(op.f(f"fk_{table}_proposed_by_users"), type_="foreignkey")
            batch.drop_column("decision_note")
            batch.drop_column("proposed_by")
