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
EMBEDDING_DIMENSIONS = 1024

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
# RM-095: imports match terms by name, ignoring case, so names are unique that way.
research_areas.append_constraint(
    Index("uq_research_areas_name_ci", text("lower(name)"), unique=True)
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
    # The decider of a VERIFIED or REJECTED entry (RM-096).
    Column("validated_by", Uuid(), ForeignKey("users.id")),
    Column("validated_at", _TIMESTAMP),
    Column("created_at", _TIMESTAMP, nullable=False),
    # Who proposed it, for researcher proposals (RM-096).
    Column("proposed_by", Uuid(), ForeignKey("users.id")),
    Column("decision_note", String(500)),
    UniqueConstraint("research_work_id", "research_area_id"),
    CheckConstraint(
        "validation_state IN ('UNVERIFIED', 'VERIFIED', 'REJECTED')",
        name="validation_state",
    ),
    CheckConstraint(
        "(validation_state = 'UNVERIFIED') = (validated_at IS NULL AND validated_by IS NULL)",
        name="decision_evidence",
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
# RM-095: imports match terms by name, ignoring case, so names are unique that way.
technologies.append_constraint(Index("uq_technologies_name_ci", text("lower(name)"), unique=True))

research_work_technologies = Table(
    "research_work_technologies",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("technology_id", Uuid(), ForeignKey("technologies.id"), nullable=False),
    Column("source_type", String(50), nullable=False),
    Column("source_record_id", Uuid(), nullable=False),
    Column("validation_state", String(20), nullable=False),
    # The decider of a VERIFIED or REJECTED entry (RM-096).
    Column("validated_by", Uuid(), ForeignKey("users.id")),
    Column("validated_at", _TIMESTAMP),
    Column("created_at", _TIMESTAMP, nullable=False),
    # Who proposed it, for researcher proposals (RM-096).
    Column("proposed_by", Uuid(), ForeignKey("users.id")),
    Column("decision_note", String(500)),
    UniqueConstraint("research_work_id", "technology_id"),
    CheckConstraint(
        "validation_state IN ('UNVERIFIED', 'VERIFIED', 'REJECTED')",
        name="validation_state",
    ),
    CheckConstraint(
        "(validation_state = 'UNVERIFIED') = (validated_at IS NULL AND validated_by IS NULL)",
        name="decision_evidence",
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


# Advisory AI assistance (RM-081). A report is created QUEUED and completed once by the
# worker; its claims and gateway provenance are then fixed. Nothing here is authoritative:
# metadata reaches validated state only through a person's RM-033 decision.
ASSISTANCE_TASKS = ("SUMMARY", "METADATA", "RESEARCH_AREAS", "VERSION_CHANGES", "RELATED_WORK")
ASSISTANCE_STATUSES = ("QUEUED", "COMPLETE", "UNAVAILABLE", "NO_CHANGES")
ai_assistance_reports = Table(
    "ai_assistance_reports",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("task", String(30), nullable=False),
    Column("status", String(20), nullable=False),
    Column("unavailable_reason", String(40)),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("submission_version_id", Uuid(), ForeignKey("submission_versions.id"), nullable=False),
    Column("submission_id", Uuid(), ForeignKey("submissions.id"), nullable=False),
    Column("processing_run_id", Uuid(), ForeignKey("document_processing_runs.id")),
    Column("compared_version_id", Uuid(), ForeignKey("submission_versions.id")),
    Column("compared_processing_run_id", Uuid(), ForeignKey("document_processing_runs.id")),
    Column("related_work_id", Uuid(), ForeignKey("research_works.id")),
    Column("related_version_id", Uuid(), ForeignKey("submission_versions.id")),
    # Search-document digests for a related-work pair, checked again before the call.
    Column("source_digests", _JSON),
    # VERSION: everyone who may read the exact source version. REQUESTER: only them.
    Column("visibility", String(20), nullable=False),
    Column("requested_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    Column("requested_at", _TIMESTAMP, nullable=False),
    Column("completed_at", _TIMESTAMP),
    Column("taxonomy_digest", String(64)),
    Column("passages_used", Integer()),
    Column("passages_total", Integer()),
    Column("claims", _JSON, nullable=False),
    Column("provenance", _JSON),
    Column("limitations", _JSON, nullable=False),
    UniqueConstraint("requested_by", "idempotency_key"),
    CheckConstraint(f"task IN {ASSISTANCE_TASKS!r}", name="task"),
    CheckConstraint(f"status IN {ASSISTANCE_STATUSES!r}", name="status"),
    CheckConstraint("visibility IN ('VERSION', 'REQUESTER')", name="visibility"),
    CheckConstraint(
        "(status = 'QUEUED') = (completed_at IS NULL)"
        " AND (status = 'UNAVAILABLE') = (unavailable_reason IS NOT NULL)",
        name="completion",
    ),
    CheckConstraint(
        "(task = 'RELATED_WORK') = (related_work_id IS NOT NULL AND visibility = 'REQUESTER')",
        name="related_work_private",
    ),
    CheckConstraint(
        "(task = 'VERSION_CHANGES') = (compared_version_id IS NOT NULL)", name="compared_version"
    ),
    Index("ix_ai_assistance_reports_version", "submission_version_id", "requested_at"),
    Index("ix_ai_assistance_reports_work", "research_work_id", "requested_by", "requested_at"),
    # The newest provider outcome, for the shared assistance state.
    Index("ix_ai_assistance_reports_completed", "completed_at"),
)


# RM-115 (ADR-019): published literature from OpenAlex, searched on the owner's request.
# External, advisory evidence: never authoritative for any ResearchMAP record.
literature_searches = Table(
    "literature_searches",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("proposal_id", Uuid(), ForeignKey("research_proposals.id"), nullable=False),
    Column("proposal_version_id", Uuid(), ForeignKey("proposal_versions.id"), nullable=False),
    Column("requested_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("requested_at", _TIMESTAMP, nullable=False),
    Column("job_id", Uuid(), ForeignKey("background_jobs.id"), nullable=False),
    Column("provider", String(30), nullable=False),
    Column("adapter_version", String(50), nullable=False),
    # Exactly what was sent: the revision's title and keywords (policy §4.3).
    Column("query_title", Text(), nullable=False),
    Column("query_keywords", _JSON, nullable=False),
    Column("query_text", Text(), nullable=False),
    Column("status", String(20), nullable=False),
    Column("failure_kind", String(30)),
    Column("total_results", Integer()),
    Column("completed_at", _TIMESTAMP),
    CheckConstraint("status IN ('queued', 'completed', 'failed')", name="status"),
    CheckConstraint(
        "failure_kind IS NULL OR failure_kind IN ('unavailable', 'rate_limited', 'rejected')",
        name="failure_kind",
    ),
    CheckConstraint("(status = 'failed') = (failure_kind IS NOT NULL)", name="failure_state"),
    CheckConstraint("(status = 'queued') = (completed_at IS NULL)", name="completion"),
    Index("ix_literature_searches_proposal", "proposal_id", "requested_at"),
    Index("ix_literature_searches_version", "proposal_version_id", "requested_at"),
)

literature_search_results = Table(
    "literature_search_results",
    metadata,
    Column(
        "search_id",
        Uuid(),
        ForeignKey("literature_searches.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("rank", Integer(), primary_key=True),
    Column("provider_work_id", Text(), nullable=False),
    Column("doi", Text()),
    Column("title", Text(), nullable=False),
    Column("authors", _JSON, nullable=False),
    Column("author_count", Integer(), nullable=False),
    Column("publication_year", Integer()),
    Column("venue", Text()),
    Column("cited_by_count", Integer(), nullable=False),
    Column("open_access_url", Text()),
    Column("landing_url", Text(), nullable=False),
    CheckConstraint("rank >= 1", name="rank"),
)

# RM-118, ADR-020: answers to questions about the user guide. The question's text is never
# stored: answers are cached by a digest of the normalised question, the guide version and
# the prompt, so the same question on the same guide is answered once.
help_answers = Table(
    "help_answers",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("question_sha256", String(64), nullable=False),
    Column("guide_version", String(16), nullable=False),
    Column("prompt_sha256", String(64), nullable=False),
    Column("kind", String(20), nullable=False),
    Column("answer", Text(), nullable=False),
    Column("section_ids", _JSON, nullable=False),
    Column("provider", String(100), nullable=False),
    Column("model", String(200), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    CheckConstraint("kind IN ('answer', 'not_covered', 'about_account')", name="kind"),
    UniqueConstraint("question_sha256", "guide_version", "prompt_sha256"),
)

# Who asked when, for the hourly limit; no question text. Kept for a day.
help_questions = Table(
    "help_questions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("user_id", Uuid(), nullable=False),
    Column("asked_at", _TIMESTAMP, nullable=False),
    Column("outcome", String(20), nullable=False),
    CheckConstraint("outcome IN ('answered', 'cached', 'unavailable')", name="outcome"),
    Index("ix_help_questions_user", "user_id", "asked_at"),
)

# RM-119, ADR-020: an examiner's questions about the exact version a review case examines.
# Only the person who asked reads them; the answer's passages point at stored chunks.
thesis_questions = Table(
    "thesis_questions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("review_case_id", Uuid(), nullable=False),
    Column("research_work_id", Uuid(), nullable=False),
    Column("submission_id", Uuid(), nullable=False),
    Column("submission_version_id", Uuid(), nullable=False),
    Column("version_number", Integer(), nullable=False),
    Column("asked_by", Uuid(), nullable=False),
    Column("asked_at", _TIMESTAMP, nullable=False),
    Column("question", Text(), nullable=False),
    Column("job_id", Uuid(), nullable=False),
    Column("status", String(20), nullable=False),
    # [{"statement": str, "passages": [n, ...]}]; no passages means unsupported.
    Column("statements", _JSON, nullable=False),
    # [{"n": int, "chunk_id": str, "page_number": int | None, "excerpt": str}]
    Column("passages", _JSON, nullable=False),
    # Retrieval and model provenance: models, scores, prompt digest.
    Column("provenance", _JSON, nullable=False),
    Column("completed_at", _TIMESTAMP),
    CheckConstraint(
        "status IN ('queued', 'answered', 'not_found', 'declined', 'unavailable')",
        name="status",
    ),
    CheckConstraint("(status = 'queued') = (completed_at IS NULL)", name="completion"),
    Index("ix_thesis_questions_asker", "asked_by", "research_work_id", "asked_at"),
)
