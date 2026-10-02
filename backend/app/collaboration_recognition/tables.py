from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)

from app.system.database import metadata

_TIMESTAMP = DateTime(timezone=True)

repository_links = Table(
    "repository_links",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column(
        "research_output_id",
        Uuid(),
        ForeignKey("research_outputs.id"),
        nullable=False,
        unique=True,
    ),
    Column("provider", String(40), nullable=False),
    Column("repository_owner", String(100), nullable=False),
    Column("repository_name", String(100), nullable=False),
    Column("repository_url", String(500), nullable=False),
    Column("linked_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    Column("linked_at", _TIMESTAMP, nullable=False),
    Column("updated_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("linked_by", "idempotency_key"),
    CheckConstraint("provider = 'github'", name="provider"),
)

repository_metadata = Table(
    "repository_metadata",
    metadata,
    Column(
        "repository_link_id",
        Uuid(),
        ForeignKey("repository_links.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("provider_repository_id", String(120)),
    Column("canonical_url", String(500)),
    Column("repository_owner", String(100)),
    Column("repository_name", String(100)),
    Column("description", Text()),
    Column("default_branch", String(250)),
    Column("primary_language", String(100)),
    Column("license_spdx", String(100)),
    Column("visibility", String(20)),
    Column("archived", Boolean()),
    Column("provider_updated_at", _TIMESTAMP),
    Column("sync_status", String(40), nullable=False),
    Column("provider", String(40)),
    Column("adapter_version", String(100)),
    Column("last_attempt_at", _TIMESTAMP),
    Column("last_success_at", _TIMESTAMP),
    Column("last_error_code", String(100)),
    Column("retry_at", _TIMESTAMP),
    CheckConstraint(
        "sync_status IN ('never_synced', 'healthy', 'unavailable', "
        "'authentication_failed', 'rate_limited', 'not_found')",
        name="sync_status",
    ),
    CheckConstraint("visibility IS NULL OR visibility IN ('public', 'private')", name="visibility"),
)

# RM-061: bounded collaboration and continuation requests. The work, the requester and
# the recipient (the work's lead researcher) are fixed when the request is created.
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

collaboration_requests = Table(
    "collaboration_requests",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("research_output_id", Uuid(), ForeignKey("research_outputs.id")),
    Column("department_id", Uuid(), ForeignKey("departments.id"), nullable=False),
    Column("kind", String(20), nullable=False),
    Column("requester_user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("recipient_user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("status", String(30), nullable=False),
    Column("current_revision", Integer(), nullable=False),
    Column("clarification_rounds", Integer(), nullable=False),
    # Counts transitions: the next transition's sequence is version + 1.
    Column("version", Integer(), nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("updated_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("requester_user_id", "idempotency_key"),
    CheckConstraint(f"kind IN {REQUEST_KINDS!r}", name="kind"),
    CheckConstraint(f"status IN {REQUEST_STATUSES!r}", name="status"),
    CheckConstraint("requester_user_id <> recipient_user_id", name="parties"),
    CheckConstraint("current_revision >= 1", name="current_revision"),
    CheckConstraint("clarification_rounds BETWEEN 0 AND 2", name="clarification_rounds"),
    CheckConstraint("version >= 1", name="version"),
    # One open request per requester and work, however a client retries.
    Index(
        "uq_collaboration_requests_open",
        "requester_user_id",
        "research_work_id",
        unique=True,
        postgresql_where=text(OPEN_REQUEST),
        sqlite_where=text(OPEN_REQUEST),
    ),
    Index("ix_collaboration_requests_recipient", "recipient_user_id", "created_at"),
    Index("ix_collaboration_requests_requester", "requester_user_id", "created_at"),
)

# The structured content of each revision. Rows are immutable (PostgreSQL trigger).
collaboration_request_revisions = Table(
    "collaboration_request_revisions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("request_id", Uuid(), ForeignKey("collaboration_requests.id"), nullable=False),
    Column("revision_number", Integer(), nullable=False),
    Column("summary", String(200), nullable=False),
    Column("plan", Text(), nullable=False),
    Column("asks_for", Text(), nullable=False),
    Column("created_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("request_id", "revision_number"),
    CheckConstraint("revision_number >= 1", name="revision_number"),
    CheckConstraint("length(summary) BETWEEN 10 AND 200", name="summary"),
    CheckConstraint("length(plan) BETWEEN 10 AND 1000", name="plan"),
    CheckConstraint("length(asks_for) BETWEEN 3 AND 500", name="asks_for"),
)

# Every state change, append-only (PostgreSQL trigger). A note is the clarification
# question or the optional reason for declining, shown only to the two parties.
collaboration_request_transitions = Table(
    "collaboration_request_transitions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("request_id", Uuid(), ForeignKey("collaboration_requests.id"), nullable=False),
    Column("sequence", Integer(), nullable=False),
    Column("action", String(30), nullable=False),
    Column("from_status", String(30)),
    Column("to_status", String(30), nullable=False),
    Column("revision_number", Integer(), nullable=False),
    Column("note", Text()),
    Column("actor_user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("actor_role", String(40), nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    Column("occurred_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("request_id", "sequence"),
    UniqueConstraint("actor_user_id", "idempotency_key"),
    CheckConstraint(f"action IN {REQUEST_ACTIONS!r}", name="action"),
    CheckConstraint("sequence >= 1", name="sequence"),
    CheckConstraint("note IS NULL OR length(note) BETWEEN 1 AND 500", name="note"),
    CheckConstraint(
        "action <> 'CLARIFICATION_REQUESTED' OR note IS NOT NULL", name="clarification_note"
    ),
    CheckConstraint("(action = 'REQUESTED') = (from_status IS NULL)", name="first_transition"),
)

# RM-061: verified institutional recognition of a work. Never a grade, score or rank.
# Only the revocation fields change, once (PostgreSQL trigger).
RECOGNITION_CATEGORIES = ("AWARD", "SHOWCASE_SELECTION", "EXTERNAL_ADOPTION", "OTHER")
REVOCATION_FIELDS = (
    "(revoked_at IS NULL AND revoked_by IS NULL AND revoked_role IS NULL"
    " AND revocation_reason IS NULL AND revocation_idempotency_key IS NULL)"
    " OR (revoked_at IS NOT NULL AND revoked_by IS NOT NULL AND revoked_role IS NOT NULL"
    " AND length(revocation_reason) BETWEEN 10 AND 1000"
    " AND revocation_idempotency_key IS NOT NULL)"
)

recognitions = Table(
    "recognitions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("research_output_id", Uuid(), ForeignKey("research_outputs.id")),
    Column("category", String(30), nullable=False),
    Column("title", String(200), nullable=False),
    Column("awarding_body", String(200), nullable=False),
    Column("achieved_on", Date(), nullable=False),
    Column("evidence_summary", Text(), nullable=False),
    Column("evidence_reference", String(500)),
    Column("granted_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("granted_role", String(40), nullable=False),
    Column("granted_at", _TIMESTAMP, nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    Column("revoked_at", _TIMESTAMP),
    Column("revoked_by", Uuid(), ForeignKey("users.id")),
    Column("revoked_role", String(40)),
    Column("revocation_reason", Text()),
    Column("revocation_idempotency_key", String(100)),
    UniqueConstraint("granted_by", "idempotency_key"),
    CheckConstraint(f"category IN {RECOGNITION_CATEGORIES!r}", name="category"),
    CheckConstraint("length(title) BETWEEN 3 AND 200", name="title"),
    CheckConstraint("length(awarding_body) BETWEEN 2 AND 200", name="awarding_body"),
    CheckConstraint("length(evidence_summary) BETWEEN 10 AND 2000", name="evidence_summary"),
    CheckConstraint(
        "evidence_reference IS NULL OR length(evidence_reference) BETWEEN 1 AND 500",
        name="evidence_reference",
    ),
    CheckConstraint(REVOCATION_FIELDS, name="revocation"),
    Index("ix_recognitions_research_work_id", "research_work_id"),
)
