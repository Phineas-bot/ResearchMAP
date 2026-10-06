"""Research areas and technologies have unique names, ignoring case (RM-095).

Historical import matches taxonomy terms by name with spaces collapsed and case folded,
so two terms with the same key would make a mapping ambiguous. The upgrade refuses,
naming them, rather than guessing which term to keep. The index enforces `lower(name)`;
the application checks the full key, as the database can't fold case.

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
        groups: dict[str, list[str]] = {}
        for name in connection.execute(sa.text(f"SELECT name FROM {table}")).scalars():
            # The same key as app.research_knowledge.taxonomy.name_key.
            groups.setdefault(" ".join(name.split()).casefold(), []).append(name)
        clashes = sorted(" / ".join(sorted(names)) for names in groups.values() if len(names) > 1)
        if clashes:
            raise RuntimeError(
                f"{table} has names that historical import can't tell apart: "
                f"{'; '.join(clashes)}. Rename one of each, then upgrade again."
            )
        op.create_index(f"uq_{table}_name_ci", table, [sa.text("lower(name)")], unique=True)


def downgrade() -> None:
    for table in TABLES:
        op.drop_index(f"uq_{table}_name_ci", table_name=table)
