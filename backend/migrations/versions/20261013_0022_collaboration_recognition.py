"""Governed collaboration and continuation requests, and verified recognition (RM-061).

Revision ID: 20261013_0022
Revises: 20261012_0021
Create Date: 2026-10-02
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261013_0022"
down_revision: str | None = "20261012_0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REQUEST_KINDS = ("CONTINUATION", "CONTRIBUTION")
REQUEST_STATUSES = ("PENDING", "CLARIFICATION_REQUESTED", "ACCEPTED", "DECLINED", "WITHDRAWN")
REQUEST_ACTIONS = (
    "REQUESTED",
    "REVISED",
    "CLARIFICATION_REQUESTED",
    "ACCEPTED",
    "DECLINED",
    "WITHDRAWN",
)
OPEN_REQUEST = "status IN ('PENDING', 'CLARIFICATION_REQUESTED')"
RECOGNITION_CATEGORIES = ("AWARD", "SHOWCASE_SELECTION", "EXTERNAL_ADOPTION", "OTHER")
REVOCATION_FIELDS = (
    "(revoked_at IS NULL AND revoked_by IS NULL AND revoked_role IS NULL"
    " AND revocation_reason IS NULL AND revocation_idempotency_key IS NULL)"
    " OR (revoked_at IS NOT NULL AND revoked_by IS NOT NULL AND revoked_role IS NOT NULL"
    " AND length(revocation_reason) BETWEEN 10 AND 1000"
    " AND revocation_idempotency_key IS NOT NULL)"
)
TABLES = (
    "recognitions",
    "collaboration_request_transitions",
    "collaboration_request_revisions",
    "collaboration_requests",
)

# A request keeps its work, parties and content; only its state moves on.
REQUEST_STATE_ONLY = """
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'collaboration requests are never deleted';
    END IF;
    IF (to_jsonb(NEW) - 'status' - 'current_revision' - 'clarification_rounds'
            - 'version' - 'updated_at')
        IS DISTINCT FROM (to_jsonb(OLD) - 'status' - 'current_revision'
            - 'clarification_rounds' - 'version' - 'updated_at') THEN
        RAISE EXCEPTION 'only the state of a collaboration request changes';
    END IF;
    RETURN NEW;
"""
# A recognition is never edited or deleted; it may be revoked once, with a reason.
REVOKE_ONCE = """
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'recognitions are never deleted';
    END IF;
    IF OLD.revoked_at IS NOT NULL THEN
        RAISE EXCEPTION 'a recognition is revoked only once';
    END IF;
    IF (to_jsonb(NEW) - 'revoked_at' - 'revoked_by' - 'revoked_role' - 'revocation_reason'
            - 'revocation_idempotency_key')
        IS DISTINCT FROM (to_jsonb(OLD) - 'revoked_at' - 'revoked_by' - 'revoked_role'
            - 'revocation_reason' - 'revocation_idempotency_key') THEN
        RAISE EXCEPTION 'only the revocation of a recognition can be recorded';
    END IF;
    RETURN NEW;
"""
TRIGGERS = (
    ("collaboration_requests_state_only", "collaboration_requests", REQUEST_STATE_ONLY),
    (
        "collaboration_request_revisions_immutable",
        "collaboration_request_revisions",
        "RAISE EXCEPTION 'collaboration request revisions are immutable';",
    ),
    (
        "collaboration_request_transitions_append_only",
        "collaboration_request_transitions",
        "RAISE EXCEPTION 'collaboration request transitions are append-only';",
    ),
    ("recognitions_revoke_once", "recognitions", REVOKE_ONCE),
)


def upgrade() -> None:
    op.create_table(
        "collaboration_requests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "research_work_id", sa.Uuid(), sa.ForeignKey("research_works.id"), nullable=False
        ),
        sa.Column("research_output_id", sa.Uuid(), sa.ForeignKey("research_outputs.id")),
        sa.Column("department_id", sa.Uuid(), sa.ForeignKey("departments.id"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("requester_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("recipient_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("current_revision", sa.Integer(), nullable=False),
        sa.Column("clarification_rounds", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("requester_user_id", "idempotency_key"),
        sa.CheckConstraint(f"kind IN {REQUEST_KINDS!r}", name="kind"),
        sa.CheckConstraint(f"status IN {REQUEST_STATUSES!r}", name="status"),
        sa.CheckConstraint("requester_user_id <> recipient_user_id", name="parties"),
        sa.CheckConstraint("current_revision >= 1", name="current_revision"),
        sa.CheckConstraint("clarification_rounds BETWEEN 0 AND 2", name="clarification_rounds"),
        sa.CheckConstraint("version >= 1", name="version"),
    )
    op.create_index(
        "uq_collaboration_requests_open",
        "collaboration_requests",
        ["requester_user_id", "research_work_id"],
        unique=True,
        postgresql_where=sa.text(OPEN_REQUEST),
        sqlite_where=sa.text(OPEN_REQUEST),
    )
    op.create_index(
        "ix_collaboration_requests_recipient",
        "collaboration_requests",
        ["recipient_user_id", "created_at"],
    )
    op.create_index(
        "ix_collaboration_requests_requester",
        "collaboration_requests",
        ["requester_user_id", "created_at"],
    )
    op.create_table(
        "collaboration_request_revisions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "request_id",
            sa.Uuid(),
            sa.ForeignKey("collaboration_requests.id"),
            nullable=False,
        ),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("summary", sa.String(200), nullable=False),
        sa.Column("plan", sa.Text(), nullable=False),
        sa.Column("asks_for", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("request_id", "revision_number"),
        sa.CheckConstraint("revision_number >= 1", name="revision_number"),
        sa.CheckConstraint("length(summary) BETWEEN 10 AND 200", name="summary"),
        sa.CheckConstraint("length(plan) BETWEEN 10 AND 1000", name="plan"),
        sa.CheckConstraint("length(asks_for) BETWEEN 3 AND 500", name="asks_for"),
    )
    op.create_table(
        "collaboration_request_transitions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "request_id",
            sa.Uuid(),
            sa.ForeignKey("collaboration_requests.id"),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(30), nullable=False),
        sa.Column("from_status", sa.String(30)),
        sa.Column("to_status", sa.String(30), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("actor_role", sa.String(40), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("request_id", "sequence"),
        sa.UniqueConstraint("actor_user_id", "idempotency_key"),
        sa.CheckConstraint(f"action IN {REQUEST_ACTIONS!r}", name="action"),
        sa.CheckConstraint("sequence >= 1", name="sequence"),
        sa.CheckConstraint("note IS NULL OR length(note) BETWEEN 1 AND 500", name="note"),
        sa.CheckConstraint(
            "action <> 'CLARIFICATION_REQUESTED' OR note IS NOT NULL",
            name="clarification_note",
        ),
        sa.CheckConstraint(
            "(action = 'REQUESTED') = (from_status IS NULL)", name="first_transition"
        ),
    )
    op.create_table(
        "recognitions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "research_work_id", sa.Uuid(), sa.ForeignKey("research_works.id"), nullable=False
        ),
        sa.Column("research_output_id", sa.Uuid(), sa.ForeignKey("research_outputs.id")),
        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("awarding_body", sa.String(200), nullable=False),
        sa.Column("achieved_on", sa.Date(), nullable=False),
        sa.Column("evidence_summary", sa.Text(), nullable=False),
        sa.Column("evidence_reference", sa.String(500)),
        sa.Column("granted_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("granted_role", sa.String(40), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_by", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("revoked_role", sa.String(40)),
        sa.Column("revocation_reason", sa.Text()),
        sa.Column("revocation_idempotency_key", sa.String(100)),
        sa.UniqueConstraint("granted_by", "idempotency_key"),
        sa.CheckConstraint(f"category IN {RECOGNITION_CATEGORIES!r}", name="category"),
        sa.CheckConstraint("length(title) BETWEEN 3 AND 200", name="title"),
        sa.CheckConstraint("length(awarding_body) BETWEEN 2 AND 200", name="awarding_body"),
        sa.CheckConstraint("length(evidence_summary) BETWEEN 10 AND 2000", name="evidence_summary"),
        sa.CheckConstraint(
            "evidence_reference IS NULL OR length(evidence_reference) BETWEEN 1 AND 500",
            name="evidence_reference",
        ),
        sa.CheckConstraint(REVOCATION_FIELDS, name="revocation"),
    )
    op.create_index("ix_recognitions_research_work_id", "recognitions", ["research_work_id"])
    if op.get_bind().dialect.name == "postgresql":
        for name, table, body in TRIGGERS:
            op.execute(
                f"CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$"
                f" BEGIN {body} END; $$"
            )
            op.execute(
                f"CREATE TRIGGER {name} BEFORE UPDATE OR DELETE ON {table}"
                f" FOR EACH ROW EXECUTE FUNCTION {name}()"
            )


def downgrade() -> None:
    # Requests, decisions and recognitions are institutional records: never discard them.
    if os.getenv("RESEARCHMAP_ENV", "development") not in {"development", "test"}:
        raise RuntimeError("RM-061 collaboration and recognition removal is forbidden here")
    connection = op.get_bind()
    for table in TABLES:
        if connection.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar_one():
            raise RuntimeError(f"Refusing to downgrade: {table} holds records that would be lost.")
    if connection.dialect.name == "postgresql":
        for name, table, _body in reversed(TRIGGERS):
            op.execute(f"DROP TRIGGER {name} ON {table}")
            op.execute(f"DROP FUNCTION {name}()")
    op.drop_index("ix_recognitions_research_work_id", table_name="recognitions")
    op.drop_table("recognitions")
    op.drop_table("collaboration_request_transitions")
    op.drop_table("collaboration_request_revisions")
    op.drop_index("ix_collaboration_requests_requester", table_name="collaboration_requests")
    op.drop_index("ix_collaboration_requests_recipient", table_name="collaboration_requests")
    op.drop_index("uq_collaboration_requests_open", table_name="collaboration_requests")
    op.drop_table("collaboration_requests")
