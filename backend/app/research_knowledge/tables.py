from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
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
from sqlalchemy.dialects.postgresql import JSONB

from app.research_knowledge.vector import Vector
from app.system.database import metadata

_TIMESTAMP = DateTime(timezone=True)
_JSON = JSON().with_variant(JSONB(), "postgresql")
EMBEDDING_DIMENSIONS = 384

# A run records everything it used when it completes, and nothing before.
COMPLETION_STATE = (
    "(completed_at IS NULL AND started_at IS NULL AND index_version_id IS NULL"
    " AND ranking_version IS NULL AND corpus IS NULL)"
    " OR (completed_at IS NOT NULL AND started_at IS NOT NULL AND index_version_id IS NOT NULL"
    " AND ranking_version IS NOT NULL AND corpus IS NOT NULL)"
)

# One row per model, revision, weights and preprocessing. Vectors from different
# index versions are never compared.
knowledge_index_versions = Table(
    "knowledge_index_versions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("model_name", String(200), nullable=False),
    Column("model_revision", String(64), nullable=False),
    Column("weights_sha256", String(64), nullable=False),
    Column("dimensions", Integer(), nullable=False),
    Column("preprocessing_version", String(50), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint(
        "model_name",
        "model_revision",
        "weights_sha256",
        "dimensions",
        "preprocessing_version",
        name="uq_knowledge_index_versions_identity",
    ),
    CheckConstraint("dimensions > 0", name="dimensions"),
)

# Derived and rebuildable: proposal revisions never change, so each vector is
# computed once per index version and reused.
proposal_text_embeddings = Table(
    "proposal_text_embeddings",
    metadata,
    Column("index_version_id", Uuid(), ForeignKey("knowledge_index_versions.id"), primary_key=True),
    Column("proposal_version_id", Uuid(), ForeignKey("proposal_versions.id"), primary_key=True),
    Column("field", String(20), primary_key=True),
    Column("text_sha256", String(64), nullable=False),
    Column("embedding", Vector(EMBEDDING_DIMENSIONS), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    CheckConstraint("field IN ('topic', 'method')", name="field"),
)

# One related-work check of one exact revision, owned by the scope that ran it.
proposal_overlap_analyses = Table(
    "proposal_overlap_analyses",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("proposal_id", Uuid(), ForeignKey("research_proposals.id"), nullable=False),
    Column("proposal_version_id", Uuid(), ForeignKey("proposal_versions.id"), nullable=False),
    Column("scope", String(20), nullable=False),
    Column("scope_department_id", Uuid(), ForeignKey("departments.id"), nullable=False),
    Column("scope_owner_id", Uuid(), ForeignKey("users.id")),
    Column("origin", String(20), nullable=False),
    Column("requested_by", Uuid(), ForeignKey("users.id")),
    Column("requested_at", _TIMESTAMP, nullable=False),
    Column("job_id", Uuid(), ForeignKey("background_jobs.id"), nullable=False),
    Column("index_version_id", Uuid(), ForeignKey("knowledge_index_versions.id")),
    Column("ranking_version", String(50)),
    # The compared revisions with their text hashes, a digest and the corpus definition.
    Column("corpus", _JSON),
    Column("started_at", _TIMESTAMP),
    Column("completed_at", _TIMESTAMP),
    CheckConstraint("scope IN ('owner', 'department')", name="scope"),
    CheckConstraint("(scope = 'owner') = (scope_owner_id IS NOT NULL)", name="scope_owner"),
    CheckConstraint("origin IN ('request', 'submission')", name="origin"),
    CheckConstraint("(origin = 'request') = (requested_by IS NOT NULL)", name="requester"),
    CheckConstraint(COMPLETION_STATE, name="completion"),
    Index(
        "ix_proposal_overlap_analyses_lookup",
        "proposal_id",
        "scope",
        "scope_department_id",
        "requested_at",
    ),
    Index("ix_proposal_overlap_analyses_version", "proposal_version_id", "requested_at"),
    # Submitting a revision queues exactly one department check for it.
    Index(
        "uq_proposal_overlap_analyses_submission",
        "proposal_version_id",
        unique=True,
        postgresql_where=text("origin = 'submission'"),
        sqlite_where=text("origin = 'submission'"),
    ),
)

proposal_overlap_matches = Table(
    "proposal_overlap_matches",
    metadata,
    Column("analysis_id", Uuid(), ForeignKey("proposal_overlap_analyses.id"), primary_key=True),
    Column("ordinal", Integer(), primary_key=True),
    Column("matched_proposal_id", Uuid(), ForeignKey("research_proposals.id"), nullable=False),
    Column("matched_version_id", Uuid(), ForeignKey("proposal_versions.id"), nullable=False),
    Column("score", Float(), nullable=False),
    Column("topic_similarity", Float()),
    Column("method_similarity", Float()),
    Column("topic_terms", _JSON, nullable=False),
    Column("method_terms", _JSON, nullable=False),
    Column("shared_keywords", _JSON, nullable=False),
    Column("same_research_type", Boolean(), nullable=False),
    UniqueConstraint("analysis_id", "matched_version_id"),
    CheckConstraint("ordinal BETWEEN 1 AND 5", name="ordinal"),
)


# Rebuildable, exact-version text chunks (RM-032). Only chunks from COMPLETE runs are
# active for retrieval; every read still applies the source SubmissionVersion's policy.
document_chunks = Table(
    "document_chunks",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column(
        "processing_run_id",
        Uuid(),
        ForeignKey("document_processing_runs.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column(
        "submission_version_id",
        Uuid(),
        ForeignKey("submission_versions.id"),
        nullable=False,
    ),
    Column("ordinal", Integer(), nullable=False),
    Column("text", Text(), nullable=False),
    Column("text_sha256", String(64), nullable=False),
    Column("source_kind", String(30), nullable=False),
    Column("page_number", Integer()),
    Column("start_offset", Integer(), nullable=False),
    Column("end_offset", Integer(), nullable=False),
    Column("chunking_version", String(50), nullable=False),
    Column("active_for_retrieval", Boolean(), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("processing_run_id", "ordinal"),
    CheckConstraint("ordinal >= 1", name="ordinal"),
    CheckConstraint("length(text_sha256) = 64", name="text_sha256"),
    CheckConstraint("source_kind IN ('pdf_page', 'docx_character')", name="source_kind"),
    CheckConstraint("start_offset >= 0 AND end_offset > start_offset", name="span"),
    CheckConstraint(
        "(source_kind = 'pdf_page' AND page_number IS NOT NULL AND page_number >= 1) OR "
        "(source_kind = 'docx_character' AND page_number IS NULL)",
        name="coordinates",
    ),
    Index("ix_document_chunks_version_active", "submission_version_id", "active_for_retrieval"),
)

# Rebuildable vectors for exact document chunks. Authorization is deliberately
# absent here: callers must freeze an authorized corpus before comparing them.
document_chunk_embeddings = Table(
    "document_chunk_embeddings",
    metadata,
    Column("index_version_id", Uuid(), ForeignKey("knowledge_index_versions.id"), primary_key=True),
    Column(
        "chunk_id", Uuid(), ForeignKey("document_chunks.id", ondelete="CASCADE"), primary_key=True
    ),
    Column("submission_version_id", Uuid(), ForeignKey("submission_versions.id"), nullable=False),
    Column(
        "processing_run_id",
        Uuid(),
        ForeignKey("document_processing_runs.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("text_sha256", String(64), nullable=False),
    Column("embedding", Vector(EMBEDDING_DIMENSIONS), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    CheckConstraint("length(text_sha256) = 64", name="text_sha256"),
    Index("ix_document_chunk_embeddings_run", "processing_run_id"),
)

# Rebuildable RM-050 projection. Authorization is always applied by joining the
# authoritative ResearchWork/team tables before this projection is read.
research_search_documents = Table(
    "research_search_documents",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column(
        "submission_version_id",
        Uuid(),
        ForeignKey("submission_versions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    ),
    Column("submission_id", Uuid(), ForeignKey("submissions.id"), nullable=False),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column(
        "processing_run_id",
        Uuid(),
        ForeignKey("document_processing_runs.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("index_version_id", Uuid(), ForeignKey("knowledge_index_versions.id")),
    Column("configuration_version", String(50), nullable=False),
    Column("source_digest", String(64), nullable=False),
    Column("title", String(300), nullable=False),
    Column("abstract", Text(), nullable=False),
    Column("keywords", _JSON, nullable=False),
    Column("permitted_text", Text(), nullable=False),
    Column("metadata_provenance", _JSON, nullable=False),
    Column("embedding", Vector(EMBEDDING_DIMENSIONS)),
    Column("submitted_at", _TIMESTAMP, nullable=False),
    Column("indexed_at", _TIMESTAMP, nullable=False),
    CheckConstraint("length(source_digest) = 64", name="source_digest"),
    Index("ix_research_search_documents_work", "research_work_id", "submitted_at"),
)
research_search_documents.append_constraint(
    Index(
        "ix_research_search_documents_text",
        text(
            "to_tsvector('simple'::regconfig, (((((title::text || ' '::text) || "
            "abstract) || ' '::text) || keywords::text) || ' '::text) || permitted_text)"
        ),
        postgresql_using="gin",
    )
)
Index(
    "ix_research_search_documents_title_trgm",
    research_search_documents.c.title,
    postgresql_using="gin",
    postgresql_ops={"title": "gin_trgm_ops"},
)

# Mutable state for the rebuildable projection. Search aggregates it only after
# applying the same visible-work predicate used for candidate retrieval.
research_search_states = Table(
    "research_search_states",
    metadata,
    Column(
        "submission_version_id",
        Uuid(),
        ForeignKey("submission_versions.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("source_digest", String(64), nullable=False),
    Column("status", String(20), nullable=False),
    Column("failure_code", String(50)),
    Column("requested_at", _TIMESTAMP, nullable=False),
    Column("completed_at", _TIMESTAMP),
    CheckConstraint("length(source_digest) = 64", name="source_digest"),
    CheckConstraint("status IN ('QUEUED', 'PROCESSING', 'READY', 'FAILED')", name="status"),
    CheckConstraint(
        "(status IN ('QUEUED', 'PROCESSING') AND completed_at IS NULL) OR "
        "(status IN ('READY', 'FAILED') AND completed_at IS NOT NULL)",
        name="terminal_time",
    ),
    CheckConstraint("status <> 'FAILED' OR failure_code IS NOT NULL", name="failed_reason"),
    Index("ix_research_search_states_work", "research_work_id", "status"),
)

# Authoritative governed classifications and explicitly validated work-to-work
# relationships (RM-052). Candidate AI/similarity suggestions are never written
# here; they remain advisory read-time evidence.
research_areas = Table(
    "research_areas",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("code", String(80), nullable=False, unique=True),
    Column("name", String(160), nullable=False),
    Column("active", Boolean(), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    CheckConstraint("length(code) BETWEEN 2 AND 80", name="code_length"),
    CheckConstraint("length(name) BETWEEN 2 AND 160", name="name_length"),
)

research_work_areas = Table(
    "research_work_areas",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("research_area_id", Uuid(), ForeignKey("research_areas.id"), nullable=False),
    Column("source_type", String(50), nullable=False),
    Column("source_record_id", Uuid(), nullable=False),
    Column("validation_state", String(20), nullable=False),
    Column("validated_by", Uuid(), ForeignKey("users.id")),
    Column("validated_at", _TIMESTAMP),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("research_work_id", "research_area_id"),
    CheckConstraint(
        "validation_state IN ('UNVERIFIED', 'VERIFIED', 'REJECTED')",
        name="validation_state",
    ),
    CheckConstraint(
        "(validation_state = 'VERIFIED') = (validated_at IS NOT NULL AND validated_by IS NOT NULL)",
        name="verified_evidence",
    ),
    Index("ix_research_work_areas_area", "research_area_id", "validation_state"),
)

# Baseline-defined governed technologies (RM-060). As with research areas, only
# explicitly verified work links are eligible for analytics or projection.
technologies = Table(
    "technologies",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("code", String(80), nullable=False, unique=True),
    Column("name", String(160), nullable=False),
    Column("active", Boolean(), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    CheckConstraint("length(code) BETWEEN 2 AND 80", name="code_length"),
    CheckConstraint("length(name) BETWEEN 2 AND 160", name="name_length"),
)

research_work_technologies = Table(
    "research_work_technologies",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("technology_id", Uuid(), ForeignKey("technologies.id"), nullable=False),
    Column("source_type", String(50), nullable=False),
    Column("source_record_id", Uuid(), nullable=False),
    Column("validation_state", String(20), nullable=False),
    Column("validated_by", Uuid(), ForeignKey("users.id")),
    Column("validated_at", _TIMESTAMP),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("research_work_id", "technology_id"),
    CheckConstraint(
        "validation_state IN ('UNVERIFIED', 'VERIFIED', 'REJECTED')",
        name="validation_state",
    ),
    CheckConstraint(
        "(validation_state = 'VERIFIED') = (validated_at IS NOT NULL AND validated_by IS NOT NULL)",
        name="verified_evidence",
    ),
    Index("ix_research_work_technologies_technology", "technology_id", "validation_state"),
)

research_relationships = Table(
    "research_relationships",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("source_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("target_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("relationship_type", String(30), nullable=False),
    Column("basis", String(60), nullable=False),
    Column("source_type", String(50), nullable=False),
    Column("source_record_id", Uuid(), nullable=False),
    Column("confidence", Float()),
    Column("validation_state", String(20), nullable=False),
    Column("validated_by", Uuid(), ForeignKey("users.id")),
    Column("validated_at", _TIMESTAMP),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("source_work_id", "target_work_id", "relationship_type"),
    CheckConstraint("source_work_id <> target_work_id", name="distinct_works"),
    CheckConstraint(
        "relationship_type IN ('RELATED_TO', 'EXTENDS', 'INSPIRED_BY')",
        name="relationship_type",
    ),
    CheckConstraint(
        "validation_state IN ('UNVERIFIED', 'VERIFIED', 'REJECTED')",
        name="validation_state",
    ),
    CheckConstraint(
        "(validation_state = 'VERIFIED') = (validated_at IS NOT NULL AND validated_by IS NOT NULL)",
        name="verified_evidence",
    ),
    CheckConstraint("confidence IS NULL OR confidence BETWEEN 0 AND 1", name="confidence"),
    Index("ix_research_relationships_source", "source_work_id", "validation_state"),
    Index("ix_research_relationships_target", "target_work_id", "validation_state"),
)

# PostgreSQL-owned status for the rebuildable RM-051 Neo4j projection. The desired digest
# changes with authoritative facts; the last projected digest remains visible while lagged.
graph_projection_states = Table(
    "graph_projection_states",
    metadata,
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), primary_key=True),
    # Null only for an explicitly invoked full rebuild; event projections name their job.
    Column("job_id", Uuid(), ForeignKey("background_jobs.id")),
    Column("desired_digest", String(64), nullable=False),
    Column("projected_digest", String(64)),
    Column("status", String(20), nullable=False),
    Column("attempts", Integer(), nullable=False),
    Column("failure_code", String(50)),
    Column("correlation_id", Uuid(), nullable=False),
    Column("requested_at", _TIMESTAMP, nullable=False),
    Column("completed_at", _TIMESTAMP),
    CheckConstraint("length(desired_digest) = 64", name="desired_digest"),
    CheckConstraint(
        "projected_digest IS NULL OR length(projected_digest) = 64", name="projected_digest"
    ),
    CheckConstraint("status IN ('QUEUED', 'PROCESSING', 'SYNCED', 'FAILED')", name="status"),
    CheckConstraint("attempts >= 0", name="attempts"),
    CheckConstraint(
        "(status IN ('QUEUED', 'PROCESSING') AND completed_at IS NULL) OR "
        "(status IN ('SYNCED', 'FAILED') AND completed_at IS NOT NULL)",
        name="terminal_time",
    ),
    CheckConstraint("status <> 'FAILED' OR failure_code IS NOT NULL", name="failed_reason"),
    Index("ix_graph_projection_states_status", "status", "requested_at"),
)
