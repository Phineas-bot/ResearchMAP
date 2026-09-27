"""Record proposal submission: the exact submitted revision, its submitter and time.

Revision ID: 20260927_0005
Revises: 20260926_0004
Create Date: 2026-09-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260927_0005"
down_revision: str | None = "20260926_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SUBMITTED_VERSION_FK = "fk_research_proposals_submitted_version_id_proposal_versions"
SUBMITTED_BY_FK = "fk_research_proposals_submitted_by_users"
QUEUE_INDEX = "ix_research_proposals_queue"
# Migration 0004 named its checks before the naming convention applied its prefix,
# so the draft-only status check carries the prefix twice.
DRAFT_ONLY_CHECK = "ck_research_proposals_ck_research_proposals_status"
STATUS_CHECK = "ck_research_proposals_status"
SUBMISSION_CHECK = "ck_research_proposals_submission"
SUBMISSION_STATE = (
    "(status = 'draft' AND submitted_at IS NULL AND submitted_version_id IS NULL"
    " AND submitted_by IS NULL)"
    " OR (status = 'submitted' AND submitted_at IS NOT NULL"
    " AND submitted_version_id IS NOT NULL AND submitted_by IS NOT NULL)"
)


def upgrade() -> None:
    op.add_column("research_proposals", sa.Column("submitted_version_id", sa.Uuid(), nullable=True))
    op.add_column("research_proposals", sa.Column("submitted_by", sa.Uuid(), nullable=True))
    op.create_index(QUEUE_INDEX, "research_proposals", ["department_id", "status", "submitted_at"])
    if op.get_bind().dialect.name == "postgresql":
        op.create_foreign_key(
            SUBMITTED_VERSION_FK,
            "research_proposals",
            "proposal_versions",
            ["submitted_version_id"],
            ["id"],
        )
        op.create_foreign_key(
            SUBMITTED_BY_FK, "research_proposals", "users", ["submitted_by"], ["id"]
        )
        op.drop_constraint(op.f(DRAFT_ONLY_CHECK), "research_proposals", type_="check")
        op.create_check_constraint(
            op.f(STATUS_CHECK), "research_proposals", "status IN ('draft', 'submitted')"
        )
        # A half-applied submission cannot be stored: every submission field is set
        # together with the status, or none is.
        op.create_check_constraint(op.f(SUBMISSION_CHECK), "research_proposals", SUBMISSION_STATE)


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.drop_constraint(op.f(SUBMISSION_CHECK), "research_proposals", type_="check")
        op.drop_constraint(op.f(STATUS_CHECK), "research_proposals", type_="check")
        # Restoring the draft-only rule fails while submitted proposals exist, so a
        # downgrade never silently turns submissions back into drafts.
        op.create_check_constraint(
            op.f(DRAFT_ONLY_CHECK), "research_proposals", "status IN ('draft')"
        )
        op.drop_constraint(SUBMITTED_BY_FK, "research_proposals", type_="foreignkey")
        op.drop_constraint(SUBMITTED_VERSION_FK, "research_proposals", type_="foreignkey")
    op.drop_index(QUEUE_INDEX, table_name="research_proposals")
    op.drop_column("research_proposals", "submitted_by")
    op.drop_column("research_proposals", "submitted_version_id")
