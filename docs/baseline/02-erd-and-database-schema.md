# ResearchMAP — ERD and Database Schema

**Scope:** Logical PostgreSQL schema for the revised V1 architecture

## 1. Data architecture principles

1. PostgreSQL is authoritative.
2. UUID primary keys are used for externally referenced entities.
3. Academic evidence and decisions are append-only or superseded, not silently overwritten.
4. Files are stored outside PostgreSQL; the database stores immutable version metadata and checksums.
5. pgvector and Neo4j are rebuildable projections.
6. Derived and external values retain provenance and validation state.
7. Authorization dimensions are available in every retrieval path.

## 2. Core ERD

```mermaid
erDiagram
    DEPARTMENT ||--o{ RESEARCHER_PROFILE : contains
    USER ||--o| RESEARCHER_PROFILE : has
    USER ||--o{ RESEARCH_PROPOSAL : owns
    RESEARCH_PROPOSAL ||--o| RESEARCH_WORK : approved_into
    RESEARCH_WORK ||--o{ RESEARCH_PARTICIPANT : includes
    USER ||--o{ RESEARCH_PARTICIPANT : participates
    RESEARCH_WORK ||--o{ SUPERVISION_ASSIGNMENT : has
    USER ||--o{ SUPERVISION_ASSIGNMENT : assigned
    WORKFLOW_TEMPLATE ||--o{ WORKFLOW_INSTANCE : instantiates
    RESEARCH_WORK ||--|| WORKFLOW_INSTANCE : follows
    RESEARCH_WORK ||--o{ SUBMISSION : requires
    SUBMISSION ||--o{ SUBMISSION_VERSION : versions
    SUBMISSION_VERSION ||--o{ COMPLIANCE_REPORT : checked_by
    SUBMISSION_VERSION ||--o{ SIMILARITY_REPORT : compared_by
    SUBMISSION_VERSION ||--o{ AI_ANALYSIS_REPORT : analyzed_by
    SUBMISSION_VERSION ||--o{ ACADEMIC_REVIEW : reviewed_by
    RESEARCH_WORK ||--o{ RESEARCH_OUTPUT : produces
    RESEARCH_OUTPUT ||--o{ PUBLICATION_REQUEST : requested_for
    PUBLICATION_REQUEST ||--o| PUBLICATION_RECORD : creates
```

## 3. Identity and organization tables

| Table | Representative fields and constraints |
|---|---|
| `faculties` | `id`, unique `code`, `name`, `status`, timestamps |
| `departments` | `id`, `faculty_id`, unique `(faculty_id, code)`, `name`, `status` |
| `users` | `id`, unique normalized `email`, `display_name`, `status`, timestamps |
| `roles` | `id`, unique `code`, `name` |
| `user_roles` | `user_id`, `role_id`, optional organizational scope, effective dates; unique active assignment |
| `researcher_profiles` | `user_id`, institutional identifier, department, researcher type, ORCID link, profile visibility |

## 4. Proposal and lifecycle tables

### `research_proposals`

- `id`, `owner_user_id`, `department_id`
- `research_type`
- `title`, `status`, `current_version_id`
- `created_at`, `submitted_at`, `decided_at`

### `proposal_versions`

- `id`, `proposal_id`, `version_number`
- `title`, `abstract`, `keywords`, `methodology_summary`
- `created_by`, `created_at`
- unique `(proposal_id, version_number)`

### `proposal_reviews`

- `id`, `proposal_version_id`, `reviewer_user_id`
- `decision`, `comments`, `created_at`
- references the exact version reviewed

### `research_works`

- `id`, optional `proposal_id`
- `department_id`, `research_type`, `title`, `status`
- `academic_period`, `visibility`
- `workflow_instance_id`
- `created_at`, `completed_at`, `archived_at`

### Participation and supervision

| Table | Key fields |
|---|---|
| `research_participants` | `research_work_id`, `user_id`, `contribution_role`, `start_at`, `end_at` |
| `supervision_assignments` | `research_work_id`, `user_id`, `assignment_role`, `start_at`, `end_at`, `assigned_by` |

Overlapping active assignments may be restricted by role-specific constraints.

## 5. Workflow tables

| Table | Key fields |
|---|---|
| `workflow_templates` | `id`, `name`, `research_type`, `version`, `status`; unique `(research_type, version)` |
| `workflow_stages` | `id`, `template_id`, `code`, `name`, `sequence`, `responsible_role`; unique stage code/sequence per template |
| `workflow_transitions` | `id`, `template_id`, `from_stage_id`, `to_stage_id`, `decision_code`, condition configuration |
| `workflow_instances` | `id`, `research_work_id`, `template_id`, `current_stage_id`, `status`, timestamps |
| `transition_history` | `id`, `instance_id`, from/to stages, actor, decision, comments, `occurred_at` |

Template versions are immutable once used by an instance.

## 6. Outputs, submissions and files

### `research_outputs`

- `id`, `research_work_id`
- `output_type`, `title`, `status`
- optional bibliographic metadata and rights state

### `submissions`

- `id`, `research_work_id`, optional `workflow_stage_id`
- `submission_type`, `title`, `status`
- unique business rule per work and requirement

### `submission_versions`

- `id`, `submission_id`, `version_number`
- `storage_key`, `original_filename`, `media_type`, `size_bytes`
- `sha256_checksum`, `uploaded_by`, `uploaded_at`
- `processing_status`
- unique `(submission_id, version_number)` and checksum policy

### `ingestion_jobs`

- `id`, `submission_version_id`, `processor_type`, `processor_version`
- `status`, `attempt_count`, timestamps, failure code/detail
- idempotency uniqueness over version, processor and processor version

### `extracted_fields`

- `id`, `ingestion_job_id`, `field_name`, structured candidate value
- `source_reference`, optional `confidence`
- `validation_state`, `verified_by`, `verified_at`

## 7. Standards, integrity and review

| Table | Purpose |
|---|---|
| `standard_profiles` | Scope, version, effective dates and status |
| `standard_rules` | Rule code, type, severity and configuration |
| `compliance_reports` | Submission version, profile version, status and summary |
| `compliance_findings` | Rule, outcome, message, source evidence and measured value |
| `similarity_reports` | Submission version, provider/corpus version, aggregate metrics and status |
| `similarity_matches` | Source work/chunk, matched spans, score and evidence |
| `ai_analysis_reports` | Task, provider, model, policy version, output, confidence and provenance |
| `academic_reviews` | Exact version, reviewer, decision, comments, evidence references and timestamp |

`SimilarityReport`, `AIAnalysisReport` and `AcademicReview` are separate tables by design.

## 8. Publication tables

### `publication_requests`

- `id`, `research_output_id`, `requested_by`, `status`
- proposed metadata/full-text flags and embargo date
- decision actor, rationale and timestamps

### `publication_records`

- `id`, `publication_request_id`, `research_output_id`
- approved public metadata snapshot
- `metadata_public`, `full_text_public`, `public_storage_key`
- `embargo_until`, `status`, `published_at`, `withdrawn_at`

Public APIs read these records rather than internal submissions.

## 9. Research knowledge tables

| Table | Key rules |
|---|---|
| `research_areas` | Governed hierarchy and unique code |
| `technologies` | Governed normalized name and aliases |
| `research_work_areas` | Work, area, source, confidence, validation state |
| `research_work_technologies` | Work, technology, source, confidence, validation state |
| `research_relationships` | From/to work, type, source, confidence, validation state; no self-edge |
| `document_chunks` | Version, ordinal, text hash, source location and visibility metadata |
| `chunk_embeddings` | Chunk, model/version and vector; unique compatible index version |

## 10. Engagement and integration tables

| Table | Purpose |
|---|---|
| `repository_links` | ResearchOutput-to-repository link and provider |
| `repository_metadata` | Cached attributed metadata, sync state and timestamps |
| `collaboration_requests` | Requester, ResearchWork, proposed contribution, status and decision history |
| `recognitions` | Work/output, type, evidence, verifier and grant date |
| `external_identifiers` | Entity, provider, external ID and source metadata |

## 11. Events, notifications and audit

| Table | Purpose |
|---|---|
| `domain_events` | Immutable domain facts with aggregate/version metadata |
| `outbox_events` | Reliable pending/processed asynchronous work |
| `notifications` | Recipient-specific in-app message, action URL and read state |
| `notification_preferences` | User channel/event preferences |
| `notification_deliveries` | Optional delivery provider, attempts and status |
| `audit_records` | Actor, action, resource, before/after references and timestamp |

## 12. Indexes and constraints

Minimum V1 indexes include:

- normalized user email and institutional identifier;
- ResearchWork department, type, status, academic period and visibility;
- active participant/supervision lookups;
- workflow current stage and transition history time;
- submission version uniqueness and checksum;
- job status and retry schedule;
- report status and submission-version foreign keys;
- publication status/embargo/publication time;
- notifications by recipient, unread state and creation time;
- GIN/full-text indexes for metadata search; and
- HNSW or IVFFlat vector index selected from measured corpus size.

Foreign keys use explicit deletion policies. Evidence-bearing rows normally use `RESTRICT` or archival state rather than cascading hard deletion.

## 13. Neo4j projection

```mermaid
flowchart TB
    R[Researcher] -->|CONTRIBUTED_TO| W[ResearchWork]
    R -->|SUPERVISED| W
    W -->|BELONGS_TO| A[ResearchArea]
    W -->|USES| T[Technology]
    W -->|RELATED_TO or EXTENDS| W2[ResearchWork]
    W -->|PRODUCED| O[ResearchOutput]
    O -->|PUBLISHED_AS| P[PublicationRecord]
```

Every projected node carries the authoritative PostgreSQL ID. Projection handlers are idempotent, and a full rebuild must be supported.

## 14. Migration and data quality

- Map legacy `Project` to `ResearchWork(type=BSC_PROJECT)`.
- Classify each `ProjectDocument` as a ResearchOutput, SubmissionVersion or both by purpose.
- Preserve original identifiers, checksums and source references.
- Reconcile duplicate people, taxonomies and repositories in staging.
- Import one verified departmental batch before wider backfill.
- Generate graph/vector projections only after authoritative validation.
