from sqlalchemy import (
    JSON,
    BigInteger,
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

BATCH_STATES = ("STAGED", "VALIDATED", "APPROVED", "REJECTED", "COMMITTED", "SUPERSEDED")
RECORD_STATUSES = ("PENDING", "VALID", "BLOCKED", "EXCLUDED", "COMMITTED")
SCAN_STATUSES = ("MISSING", "PENDING_SCAN", "CLEAN", "INFECTED")

# One staged historical batch for one department (RM-082). Its state moves forward
# through validation, approval and commit; any change before commit returns it to STAGED.
import_batches = Table(
    "import_batches",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("department_id", Uuid(), ForeignKey("departments.id"), nullable=False),
    Column("label", String(200), nullable=False),
    Column("schema_version", String(40), nullable=False),
    Column("manifest_sha256", String(64), nullable=False),
    Column("record_count", Integer(), nullable=False),
    Column("state", String(20), nullable=False),
    Column("validation_digest", String(64)),
    Column("validated_at", _TIMESTAMP),
    Column("created_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("updated_at", _TIMESTAMP, nullable=False),
    Column("committed_by", Uuid(), ForeignKey("users.id")),
    Column("committed_at", _TIMESTAMP),
    Column("superseded_by", Uuid(), ForeignKey("users.id")),
    Column("superseded_at", _TIMESTAMP),
    Column("supersession_rationale", Text()),
    UniqueConstraint("created_by", "idempotency_key"),
    CheckConstraint(f"state IN {BATCH_STATES!r}", name="state"),
    CheckConstraint("record_count BETWEEN 1 AND 500", name="record_count"),
    CheckConstraint("length(manifest_sha256) = 64", name="manifest_sha256"),
    CheckConstraint("(validation_digest IS NULL) = (validated_at IS NULL)", name="validation"),
    CheckConstraint(
        "(state IN ('COMMITTED', 'SUPERSEDED')) = (committed_at IS NOT NULL)"
        " AND (committed_at IS NULL) = (committed_by IS NULL)",
        name="commit",
    ),
    CheckConstraint(
        "(state = 'SUPERSEDED') = (superseded_at IS NOT NULL)"
        " AND (superseded_at IS NULL) = (superseded_by IS NULL)"
        " AND (superseded_at IS NULL) = (supersession_rationale IS NULL)",
        name="supersession",
    ),
    Index("ix_import_batches_department", "department_id", "created_at"),
)

# One manifest record: its source data, its staged file and scan, its last validation
# result and, once committed, the authoritative records it became.
import_records = Table(
    "import_records",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("batch_id", Uuid(), ForeignKey("import_batches.id"), nullable=False),
    Column("ordinal", Integer(), nullable=False),
    Column("source_id", String(120), nullable=False),
    Column("payload", _JSON, nullable=False),
    Column("status", String(20), nullable=False),
    Column("issues", _JSON, nullable=False),
    Column("declared_sha256", String(64)),
    Column("declared_filename", String(255)),
    Column("storage_id", String(32), unique=True),
    Column("file_sha256", String(64)),
    Column("file_size", BigInteger()),
    Column("media_type", String(100)),
    Column("scan_status", String(20), nullable=False),
    Column("scanner", String(40)),
    Column("scanner_version", String(200)),
    Column("scan_finding", String(200)),
    Column("scanned_at", _TIMESTAMP),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id")),
    Column("submission_version_id", Uuid(), ForeignKey("submission_versions.id")),
    Column("committed_at", _TIMESTAMP),
    UniqueConstraint("batch_id", "source_id"),
    UniqueConstraint("batch_id", "ordinal"),
    CheckConstraint(f"status IN {RECORD_STATUSES!r}", name="status"),
    CheckConstraint(f"scan_status IN {SCAN_STATUSES!r}", name="scan_status"),
    CheckConstraint("ordinal >= 1", name="ordinal"),
    CheckConstraint(
        "(status = 'COMMITTED') = (research_work_id IS NOT NULL"
        " AND submission_version_id IS NOT NULL AND committed_at IS NOT NULL)",
        name="commit",
    ),
    CheckConstraint("(scan_status = 'MISSING') = (storage_id IS NULL)", name="file"),
)

# A research administrator's reconciliation decision. Append-only (PostgreSQL trigger):
# the newest decision for a record, kind and subject is the one in force.
import_reconciliations = Table(
    "import_reconciliations",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("record_id", Uuid(), ForeignKey("import_records.id"), nullable=False),
    Column("kind", String(20), nullable=False),
    Column("subject", String(320), nullable=False),
    Column("decision", String(20), nullable=False),
    Column("target_id", Uuid()),
    Column("rationale", Text()),
    Column("decided_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("decided_at", _TIMESTAMP, nullable=False),
    CheckConstraint("kind IN ('PERSON', 'RESEARCH_AREA', 'DUPLICATE', 'RECORD')", name="kind"),
    CheckConstraint(
        "decision IN ('MAPPED', 'NOT_DUPLICATE', 'EXCLUDED', 'INCLUDED')", name="decision"
    ),
    CheckConstraint("(decision = 'MAPPED') = (target_id IS NOT NULL)", name="target"),
    CheckConstraint("rationale IS NULL OR length(rationale) BETWEEN 10 AND 2000", name="rationale"),
    Index("ix_import_reconciliations_record", "record_id", "kind", "subject", "decided_at"),
)

# The owning Department Coordinator's or Faculty Administrator's decision on the exact
# validation report it names. Append-only (PostgreSQL trigger).
import_approvals = Table(
    "import_approvals",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("batch_id", Uuid(), ForeignKey("import_batches.id"), nullable=False),
    Column("outcome", String(20), nullable=False),
    Column("rationale", Text(), nullable=False),
    Column("validation_digest", String(64), nullable=False),
    Column("decided_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("decided_as_role", String(60), nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    Column("decided_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("decided_by", "idempotency_key"),
    CheckConstraint("outcome IN ('APPROVED', 'REJECTED')", name="outcome"),
    CheckConstraint("length(rationale) BETWEEN 10 AND 2000", name="rationale"),
    Index("ix_import_approvals_batch", "batch_id", "decided_at"),
)
