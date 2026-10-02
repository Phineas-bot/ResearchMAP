from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.system.database import metadata

_TIMESTAMP = DateTime(timezone=True)
_JSON = JSON().with_variant(JSONB(), "postgresql")

METADATA_FIELDS = (
    "TITLE",
    "PUBLIC_SUMMARY",
    "RESEARCH_TYPE",
    "OUTPUT_TYPE",
    "FACULTY",
    "DEPARTMENT",
)
EMBARGO_SCOPES = ("NONE", "FULL_TEXT", "ALL_CONTENT")
DECISION_OUTCOMES = ("APPROVED", "REJECTED")


publication_requests = Table(
    "publication_requests",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("research_output_id", Uuid(), ForeignKey("research_outputs.id"), nullable=False),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("department_id", Uuid(), ForeignKey("departments.id"), nullable=False),
    Column("faculty_id", Uuid(), ForeignKey("faculties.id"), nullable=False),
    Column("requested_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    Column("request_digest", String(64), nullable=False),
    Column("metadata_fields", _JSON, nullable=False),
    Column("output_title", String(300), nullable=False),
    Column("public_summary", Text()),
    Column("research_type", String(40), nullable=False),
    Column("output_type", String(20), nullable=False),
    Column("faculty_name", String(200), nullable=False),
    Column("department_name", String(200), nullable=False),
    Column("rights_basis", Text(), nullable=False),
    Column("full_text_permission", Boolean(), nullable=False),
    Column("source_submission_version_id", Uuid(), ForeignKey("submission_versions.id")),
    Column("source_version_number", Integer()),
    Column("source_original_filename", String(255)),
    Column("source_media_type", String(100)),
    Column("source_sha256", String(64)),
    Column("source_storage_id", String(32)),
    Column("embargo_scope", String(20), nullable=False),
    Column("embargo_until", _TIMESTAMP),
    Column("eligibility_reason", String(80), nullable=False),
    Column("work_status", String(20), nullable=False),
    Column("requested_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("requested_by", "idempotency_key"),
    CheckConstraint("length(request_digest) = 64", name="request_digest"),
    CheckConstraint("length(rights_basis) BETWEEN 10 AND 2000", name="rights_basis"),
    CheckConstraint(f"embargo_scope IN {EMBARGO_SCOPES!r}", name="embargo_scope"),
    CheckConstraint(
        "(embargo_scope = 'NONE' AND embargo_until IS NULL) OR "
        "(embargo_scope <> 'NONE' AND embargo_until IS NOT NULL)",
        name="embargo_time",
    ),
    CheckConstraint(
        "(full_text_permission AND source_submission_version_id IS NOT NULL "
        "AND source_version_number IS NOT NULL AND source_original_filename IS NOT NULL "
        "AND source_media_type IS NOT NULL AND source_sha256 IS NOT NULL "
        "AND source_storage_id IS NOT NULL) OR "
        "(NOT full_text_permission AND source_submission_version_id IS NULL "
        "AND source_version_number IS NULL AND source_original_filename IS NULL "
        "AND source_media_type IS NULL AND source_sha256 IS NULL AND source_storage_id IS NULL)",
        name="full_text_source",
    ),
    CheckConstraint(
        "(metadata_fields ? 'PUBLIC_SUMMARY') = (public_summary IS NOT NULL)",
        name="public_summary_selection",
    ),
    CheckConstraint(
        "jsonb_typeof(metadata_fields) = 'array' "
        "AND metadata_fields <@ "
        '\'["TITLE", "PUBLIC_SUMMARY", "RESEARCH_TYPE", "OUTPUT_TYPE", '
        '"FACULTY", "DEPARTMENT"]\'::jsonb '
        "AND metadata_fields @> '[\"TITLE\"]'::jsonb",
        name="metadata_allowlist",
    ),
    Index("ix_publication_requests_faculty_time", "faculty_id", "requested_at"),
    Index("ix_publication_requests_output", "research_output_id", "requested_at"),
)


publication_decisions = Table(
    "publication_decisions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column(
        "publication_request_id",
        Uuid(),
        ForeignKey("publication_requests.id"),
        nullable=False,
        unique=True,
    ),
    Column("outcome", String(20), nullable=False),
    Column("rationale", Text(), nullable=False),
    Column("decided_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("decided_as_role", String(60), nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    Column("decision_digest", String(64), nullable=False),
    Column("decided_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("decided_by", "idempotency_key"),
    CheckConstraint(f"outcome IN {DECISION_OUTCOMES!r}", name="outcome"),
    CheckConstraint("length(rationale) BETWEEN 10 AND 2000", name="rationale"),
    CheckConstraint("length(decision_digest) = 64", name="decision_digest"),
    Index("ix_publication_decisions_time", "decided_at"),
)


publication_records = Table(
    "publication_records",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("public_identifier", String(80), nullable=False, unique=True),
    Column("publication_request_id", Uuid(), ForeignKey("publication_requests.id"), nullable=False),
    Column(
        "publication_decision_id", Uuid(), ForeignKey("publication_decisions.id"), nullable=False
    ),
    Column("research_output_id", Uuid(), ForeignKey("research_outputs.id"), nullable=False),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("source_submission_version_id", Uuid(), ForeignKey("submission_versions.id")),
    Column("source_storage_id", String(32)),
    Column("source_sha256", String(64)),
    Column("metadata_fields", _JSON, nullable=False),
    Column("title", String(300)),
    Column("public_summary", Text()),
    Column("research_type", String(40)),
    Column("output_type", String(20)),
    Column("faculty_name", String(200)),
    Column("department_name", String(200)),
    Column("full_text_permitted", Boolean(), nullable=False),
    Column("embargo_scope", String(20), nullable=False),
    Column("embargo_until", _TIMESTAMP),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("publication_request_id"),
    UniqueConstraint("publication_decision_id"),
    UniqueConstraint("research_output_id"),
    CheckConstraint(f"embargo_scope IN {EMBARGO_SCOPES!r}", name="embargo_scope"),
    CheckConstraint(
        "(embargo_scope = 'NONE' AND embargo_until IS NULL) OR "
        "(embargo_scope <> 'NONE' AND embargo_until IS NOT NULL)",
        name="embargo_time",
    ),
    CheckConstraint(
        "(full_text_permitted AND source_submission_version_id IS NOT NULL "
        "AND source_storage_id IS NOT NULL AND source_sha256 IS NOT NULL) OR "
        "(NOT full_text_permitted AND source_submission_version_id IS NULL "
        "AND source_storage_id IS NULL AND source_sha256 IS NULL)",
        name="full_text_source",
    ),
    CheckConstraint(
        "jsonb_typeof(metadata_fields) = 'array' "
        "AND metadata_fields <@ "
        '\'["TITLE", "PUBLIC_SUMMARY", "RESEARCH_TYPE", "OUTPUT_TYPE", '
        '"FACULTY", "DEPARTMENT"]\'::jsonb '
        "AND metadata_fields @> '[\"TITLE\"]'::jsonb",
        name="metadata_allowlist",
    ),
    CheckConstraint(
        "(metadata_fields ? 'TITLE') = (title IS NOT NULL) "
        "AND (metadata_fields ? 'PUBLIC_SUMMARY') = (public_summary IS NOT NULL) "
        "AND (metadata_fields ? 'RESEARCH_TYPE') = (research_type IS NOT NULL) "
        "AND (metadata_fields ? 'OUTPUT_TYPE') = (output_type IS NOT NULL) "
        "AND (metadata_fields ? 'FACULTY') = (faculty_name IS NOT NULL) "
        "AND (metadata_fields ? 'DEPARTMENT') = (department_name IS NOT NULL)",
        name="selected_values",
    ),
    Index("ix_publication_records_created", "created_at"),
)


# RM-071: the approved author and research-area selection, frozen with the request.
publication_request_authors = Table(
    "publication_request_authors",
    metadata,
    Column(
        "publication_request_id",
        Uuid(),
        ForeignKey("publication_requests.id"),
        primary_key=True,
    ),
    Column("position", Integer(), primary_key=True),
    Column("user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("display_name", String(200), nullable=False),
    UniqueConstraint("publication_request_id", "user_id"),
    CheckConstraint("position BETWEEN 1 AND 50", name="position"),
)

publication_request_research_areas = Table(
    "publication_request_research_areas",
    metadata,
    Column(
        "publication_request_id",
        Uuid(),
        ForeignKey("publication_requests.id"),
        primary_key=True,
    ),
    Column("position", Integer(), primary_key=True),
    Column("research_area_id", Uuid(), ForeignKey("research_areas.id"), nullable=False),
    Column("name", String(160), nullable=False),
    UniqueConstraint("publication_request_id", "research_area_id"),
    CheckConstraint("position BETWEEN 1 AND 20", name="position"),
)

# The public projection keeps display values only: no user or area identifiers.
publication_record_authors = Table(
    "publication_record_authors",
    metadata,
    Column("publication_record_id", Uuid(), ForeignKey("publication_records.id"), primary_key=True),
    Column("position", Integer(), primary_key=True),
    Column("display_name", String(200), nullable=False),
    CheckConstraint("position BETWEEN 1 AND 50", name="position"),
)

publication_record_research_areas = Table(
    "publication_record_research_areas",
    metadata,
    Column("publication_record_id", Uuid(), ForeignKey("publication_records.id"), primary_key=True),
    Column("position", Integer(), primary_key=True),
    Column("name", String(160), nullable=False),
    CheckConstraint("position BETWEEN 1 AND 20", name="position"),
)

# Withdrawal and embargo release are appended facts: the record itself never changes.
publication_withdrawals = Table(
    "publication_withdrawals",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column(
        "publication_record_id",
        Uuid(),
        ForeignKey("publication_records.id"),
        nullable=False,
        unique=True,
    ),
    Column("rationale", Text(), nullable=False),
    Column("withdrawn_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("withdrawn_as_role", String(60), nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    Column("withdrawal_digest", String(64), nullable=False),
    Column("withdrawn_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("withdrawn_by", "idempotency_key"),
    CheckConstraint("length(rationale) BETWEEN 10 AND 2000", name="rationale"),
    CheckConstraint("length(withdrawal_digest) = 64", name="withdrawal_digest"),
)

publication_embargo_releases = Table(
    "publication_embargo_releases",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column(
        "publication_record_id",
        Uuid(),
        ForeignKey("publication_records.id"),
        nullable=False,
        unique=True,
    ),
    Column("embargo_scope", String(20), nullable=False),
    Column("embargo_until", _TIMESTAMP, nullable=False),
    Column("released_at", _TIMESTAMP, nullable=False),
    CheckConstraint("embargo_scope IN ('FULL_TEXT', 'ALL_CONTENT')", name="embargo_scope"),
    CheckConstraint("released_at >= embargo_until", name="released_after_embargo"),
)
