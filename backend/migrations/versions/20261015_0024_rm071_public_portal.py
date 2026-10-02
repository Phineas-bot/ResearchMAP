"""Approved authors and areas, withdrawal and embargo release for public access (RM-071).

Revision ID: 20261015_0024
Revises: 20261014_0023
"""

import os

import sqlalchemy as sa
from alembic import op

revision = "20261015_0024"
down_revision = "20261014_0023"
branch_labels = None
depends_on = None

TABLES = (
    "publication_embargo_releases",
    "publication_withdrawals",
    "publication_record_research_areas",
    "publication_record_authors",
    "publication_request_research_areas",
    "publication_request_authors",
)


def upgrade() -> None:
    op.create_table(
        "publication_request_authors",
        sa.Column("publication_request_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.CheckConstraint(
            "position BETWEEN 1 AND 50", name=op.f("ck_publication_request_authors_position")
        ),
        sa.ForeignKeyConstraint(
            ["publication_request_id"],
            ["publication_requests.id"],
            name=op.f("fk_publication_request_authors_publication_request_id_publication_requests"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_publication_request_authors_user_id_users")
        ),
        sa.PrimaryKeyConstraint(
            "publication_request_id", "position", name=op.f("pk_publication_request_authors")
        ),
        sa.UniqueConstraint(
            "publication_request_id",
            "user_id",
            name=op.f("uq_publication_request_authors_publication_request_id_user_id"),
        ),
    )
    op.create_table(
        "publication_request_research_areas",
        sa.Column("publication_request_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("research_area_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.CheckConstraint(
            "position BETWEEN 1 AND 20",
            name=op.f("ck_publication_request_research_areas_position"),
        ),
        sa.ForeignKeyConstraint(
            ["publication_request_id"],
            ["publication_requests.id"],
            name=op.f(
                "fk_publication_request_research_areas_publication_request_id_publication_requests"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["research_area_id"],
            ["research_areas.id"],
            name=op.f("fk_publication_request_research_areas_research_area_id_research_areas"),
        ),
        sa.PrimaryKeyConstraint(
            "publication_request_id",
            "position",
            name=op.f("pk_publication_request_research_areas"),
        ),
        sa.UniqueConstraint(
            "publication_request_id",
            "research_area_id",
            name=op.f(
                "uq_publication_request_research_areas_publication_request_id_research_area_id"
            ),
        ),
    )
    # The public projection keeps display values only: no user or area identifiers.
    op.create_table(
        "publication_record_authors",
        sa.Column("publication_record_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.CheckConstraint(
            "position BETWEEN 1 AND 50", name=op.f("ck_publication_record_authors_position")
        ),
        sa.ForeignKeyConstraint(
            ["publication_record_id"],
            ["publication_records.id"],
            name=op.f("fk_publication_record_authors_publication_record_id_publication_records"),
        ),
        sa.PrimaryKeyConstraint(
            "publication_record_id", "position", name=op.f("pk_publication_record_authors")
        ),
    )
    op.create_table(
        "publication_record_research_areas",
        sa.Column("publication_record_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.CheckConstraint(
            "position BETWEEN 1 AND 20",
            name=op.f("ck_publication_record_research_areas_position"),
        ),
        sa.ForeignKeyConstraint(
            ["publication_record_id"],
            ["publication_records.id"],
            name=op.f(
                "fk_publication_record_research_areas_publication_record_id_publication_records"
            ),
        ),
        sa.PrimaryKeyConstraint(
            "publication_record_id",
            "position",
            name=op.f("pk_publication_record_research_areas"),
        ),
    )
    op.create_table(
        "publication_withdrawals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("publication_record_id", sa.Uuid(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("withdrawn_by", sa.Uuid(), nullable=False),
        sa.Column("withdrawn_as_role", sa.String(60), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("withdrawal_digest", sa.String(64), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(rationale) BETWEEN 10 AND 2000",
            name=op.f("ck_publication_withdrawals_rationale"),
        ),
        sa.CheckConstraint(
            "length(withdrawal_digest) = 64",
            name=op.f("ck_publication_withdrawals_withdrawal_digest"),
        ),
        sa.ForeignKeyConstraint(
            ["publication_record_id"],
            ["publication_records.id"],
            name=op.f("fk_publication_withdrawals_publication_record_id_publication_records"),
        ),
        sa.ForeignKeyConstraint(
            ["withdrawn_by"],
            ["users.id"],
            name=op.f("fk_publication_withdrawals_withdrawn_by_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_publication_withdrawals")),
        sa.UniqueConstraint(
            "publication_record_id", name=op.f("uq_publication_withdrawals_publication_record_id")
        ),
        sa.UniqueConstraint(
            "withdrawn_by",
            "idempotency_key",
            name=op.f("uq_publication_withdrawals_withdrawn_by_idempotency_key"),
        ),
    )
    op.create_table(
        "publication_embargo_releases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("publication_record_id", sa.Uuid(), nullable=False),
        sa.Column("embargo_scope", sa.String(20), nullable=False),
        sa.Column("embargo_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "embargo_scope IN ('FULL_TEXT', 'ALL_CONTENT')",
            name=op.f("ck_publication_embargo_releases_embargo_scope"),
        ),
        sa.CheckConstraint(
            "released_at >= embargo_until",
            name=op.f("ck_publication_embargo_releases_released_after_embargo"),
        ),
        sa.ForeignKeyConstraint(
            ["publication_record_id"],
            ["publication_records.id"],
            name=op.f("fk_publication_embargo_releases_publication_record_id_publication_records"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_publication_embargo_releases")),
        sa.UniqueConstraint(
            "publication_record_id",
            name=op.f("uq_publication_embargo_releases_publication_record_id"),
        ),
    )
    if op.get_bind().dialect.name == "postgresql":
        # Same rule as RM-070 evidence: these facts are appended, never rewritten.
        for table in TABLES:
            op.execute(
                f"CREATE TRIGGER trg_{table}_immutable BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION forbid_publication_evidence_change()"
            )


def downgrade() -> None:
    if os.getenv("RESEARCHMAP_ENV", "development") not in {"development", "test"}:
        raise RuntimeError("RM-071 publication evidence removal is forbidden in production")
    connection = op.get_bind()
    for table in TABLES:
        if connection.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar_one():
            raise RuntimeError("RM-071 schema removal requires an empty development/test database")
    for table in TABLES:
        if connection.dialect.name == "postgresql":
            op.execute(f"DROP TRIGGER trg_{table}_immutable ON {table}")
        op.drop_table(table)
