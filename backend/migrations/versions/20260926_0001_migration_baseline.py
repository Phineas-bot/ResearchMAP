"""Establish the ResearchMAP migration baseline.

Revision ID: 20260926_0001
Revises:
Create Date: 2026-09-26
"""

from collections.abc import Sequence

revision: str = "20260926_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Mark databases that have adopted the managed migration contract."""


def downgrade() -> None:
    """Return a test database to the pre-migration baseline."""
