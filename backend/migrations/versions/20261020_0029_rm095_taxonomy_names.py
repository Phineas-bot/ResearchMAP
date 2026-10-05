"""Research areas and technologies have unique names, ignoring case (RM-095).

Historical import matches taxonomy terms by name, case-insensitively, so two terms that
differ only in case would make a mapping ambiguous. The upgrade refuses, naming the
duplicates, rather than guessing which term to keep.

Revision ID: 20261020_0029
Revises: 20261019_0028
"""

import sqlalchemy as sa
from alembic import op

revision = "20261020_0029"
down_revision = "20261019_0028"
branch_labels = None
depends_on = None

TABLES = ("research_areas", "technologies")


def upgrade() -> None:
    connection = op.get_bind()
    for table in TABLES:
        duplicates = (
            connection.execute(
                sa.text(f"SELECT lower(name) FROM {table} GROUP BY lower(name) HAVING count(*) > 1")
            )
            .scalars()
            .all()
        )
        if duplicates:
            raise RuntimeError(
                f"{table} has names that differ only in case: {', '.join(sorted(duplicates))}. "
                "Rename one of each pair, then upgrade again."
            )
        op.create_index(f"uq_{table}_name_ci", table, [sa.text("lower(name)")], unique=True)


def downgrade() -> None:
    for table in TABLES:
        op.drop_index(f"uq_{table}_name_ci", table_name=table)
