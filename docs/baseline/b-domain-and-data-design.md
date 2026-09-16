# ResearchMAP — Domain and Data Design

**Document:** Workstream B
**Scope:** Revised V1 architecture baseline

## Contents

1. Domain principles and bounded contexts
2. Core aggregate model
3. Research lifecycle and workflow
4. Core entities
5. Submission, quality and review
6. Outputs and publication
7. Relational data groups
8. Knowledge graph and semantic projections
9. Provenance and AI-derived data
10. Visibility and governance
11. Events, notifications and integrations
12. Migration and compatibility

## 1. Domain principles and bounded contexts

### 1.1 Principles

- `ResearchWork` is the central institutional aggregate.
- PostgreSQL is authoritative; Neo4j and pgvector are projections.
- Submission versions and academic decisions are append-only evidence.
- AI-derived values are candidates or evidence, never silent authority.
- Public data is created through an explicit publication projection.

### 1.2 Bounded contexts

| Context | Responsibility |
|---|---|
| Identity and Organization | Users, researcher profiles, roles, faculties and departments |
| Research Lifecycle | Proposals, ResearchWorks, participation, supervision and workflows |
| Documents and Submissions | Outputs, submissions, immutable versions and processing jobs |
| Review, Quality and Integrity | Standards, findings, similarity evidence and academic decisions |
| Research Knowledge | Taxonomies, semantic indexes, graph relationships, coverage and lineage |
| Publication | Requests, approvals, embargoes and public projections |
| Collaboration and Recognition | Collaboration requests, continuation opportunities and verified achievements |
| Governance and Integration | Authorization, audit, notifications, provenance and provider adapters |

## 2. Core aggregate model

```mermaid
classDiagram
    class ResearchProposal
    class ResearchWork
    class WorkflowInstance
    class ResearchParticipant
    class Submission
    class SubmissionVersion
    class AcademicReview
    class ResearchOutput
    class PublicationRecord

    ResearchProposal --> ResearchWork : approved into
    ResearchWork --> WorkflowInstance : follows
    ResearchWork --> ResearchParticipant : includes
    ResearchWork --> Submission : requires
    Submission --> SubmissionVersion : versions
    SubmissionVersion --> AcademicReview : reviewed through
    ResearchWork --> ResearchOutput : produces
    ResearchOutput --> PublicationRecord : published as
```

`ResearchWork` owns lifecycle state, research type, organizational scope, participation, supervision, workflow assignment and references to submissions and outputs. Evidence-heavy entities remain separate aggregates so they can preserve independent histories.

## 3. Research lifecycle and workflow

### 3.1 Lifecycle

```mermaid
stateDiagram-v2
    [*] --> ProposalDraft
    ProposalDraft --> ProposalReview : submit
    ProposalReview --> ProposalDraft : request revision
    ProposalReview --> Active : approve
    Active --> UnderReview : submit governed version
    UnderReview --> Active : request corrections
    UnderReview --> Completed : final approval
    Completed --> Archived
    Archived --> Published : approve publication
```

Archiving, recognition, continuation and publication are separate processes. Publication is never an automatic result of completion.

### 3.2 Configurable workflow domain

| Entity | Purpose |
|---|---|
| `WorkflowTemplate` | Versioned workflow definition for a research type |
| `WorkflowStage` | Ordered stage, responsible role and required gate |
| `WorkflowTransition` | Allowed movement, conditions and decision types |
| `WorkflowInstance` | Template version assigned to one ResearchWork |
| `TransitionHistory` | Actor, decision, comments and timestamp |

Templates remain simple V1 configuration, not a generic BPM engine.

## 4. Core entities

| Entity | Purpose | Important rule |
|---|---|---|
| `User` / `ResearcherProfile` | Identity and research attributes | Roles are capabilities, not exclusive person types |
| `ResearchProposal` | Candidate idea and overlap evidence | Keeps versions and review decisions |
| `ResearchWork` | Canonical lifecycle record | Supports BSc, Master's and faculty research |
| `ResearchParticipant` | Person-to-work contribution | Supports individuals, groups and faculty contributors |
| `SupervisionAssignment` | Supervisor, reviewer or examiner history | Role and date range are retained |
| `ResearchOutput` | Thesis, article, dataset, software or presentation | Can have repository and publication metadata |
| `Submission` | Governed delivery requirement | Belongs to one ResearchWork and workflow purpose |
| `SubmissionVersion` | Immutable uploaded evidence | Unique version number and checksum |
| `StandardProfile` | Versioned compliance standard | Reports retain the exact version used |
| `ComplianceReport` | Structure and formatting findings | Findings are explainable and reviewable |
| `SimilarityReport` | Internal and optional external match evidence | Score is not a misconduct decision |
| `AIAnalysisReport` | AI summaries, classification or experimental risk | Stores provider, model and provenance |
| `AcademicReview` | Authorized feedback and decision | Only authorized reviewers transition academic state |
| `PublicationRecord` | Approved public projection | Controls metadata, file and embargo independently |

## 5. Submission, quality and review

### 5.1 Versioning model

```mermaid
flowchart TB
    RW[ResearchWork] --> S[Submission]
    S --> V1[Version 1]
    S --> V2[Version 2]
    S --> V3[Version 3]
    V1 --> R1[Review]
    R1 --> V2
    V2 --> R2[Review]
    R2 --> V3
    V3 --> A[Approved version]
```

### 5.2 Invariants

- A SubmissionVersion belongs to exactly one Submission.
- Version numbers increase monotonically within a Submission.
- Original file, checksum, uploader and upload time cannot be edited.
- Reports and reviews reference the exact evaluated version.
- Corrections create a new version; they do not overwrite evidence.
- Deletion follows governed retention or archival policy.

### 5.3 Evidence separation

```mermaid
flowchart TB
    V[SubmissionVersion] --> C[ComplianceReport]
    V --> S[SimilarityReport]
    V --> A[AIAnalysisReport]
    C --> H[AcademicReview]
    S --> H
    A --> H
    H --> D[Approve, correct or escalate]
```

Compliance, similarity and AI-authorship risk must never be collapsed into a single “cheating score.”

## 6. Outputs and publication

### 6.1 Output types

`THESIS`, `DISSERTATION`, `ARTICLE`, `DATASET`, `SOFTWARE`, `POSTER`, `PRESENTATION` and other institutionally governed output types.

### 6.2 Publication boundary

```mermaid
flowchart TB
    I[Internal ResearchMAP records] --> G[Publication governance]
    G -->|approve| R[PublicationRecord]
    R --> P[Public portal]
    G -->|reject| I
```

`PublicationRecord` stores approved metadata fields, full-text permission, embargo date, publication state and withdrawal history. Public services never traverse internal submissions directly.

## 7. Relational data groups

### 7.1 Identity, organization and lifecycle

- `users`, `roles`, `user_roles`
- `faculties`, `departments`, `researcher_profiles`
- `research_proposals`, `proposal_versions`, `proposal_reviews`
- `research_works`, `research_participants`, `supervision_assignments`
- `workflow_templates`, `workflow_stages`, `workflow_transitions`
- `workflow_instances`, `transition_history`

### 7.2 Documents, quality and publication

- `research_outputs`
- `submissions`, `submission_versions`
- `ingestion_jobs`, `extracted_fields`
- `standard_profiles`, `standard_rules`
- `compliance_reports`, `compliance_findings`
- `similarity_reports`, `similarity_matches`
- `ai_analysis_reports`
- `academic_reviews`
- `publication_requests`, `publication_records`

### 7.3 Knowledge and engagement

- `research_areas`, `technologies`, `research_work_areas`, `research_work_technologies`
- `research_relationships`
- `repository_links`, `repository_metadata`
- `collaboration_requests`, `recognitions`
- `notifications`, `notification_preferences`, `notification_deliveries`
- `domain_events`, `outbox_events`, `audit_records`

## 8. Knowledge graph and semantic projections

### 8.1 Neo4j ontology

| Node / relationship | Authoritative source | Meaning |
|---|---|---|
| `ResearchWork` | `research_works` | Canonical institutional research record |
| `Researcher` | Users and researcher profiles | Contributor, supervisor or reviewer |
| `ResearchArea`, `Technology` | Governed vocabularies | Classification context |
| `ResearchOutput`, `Repository` | Outputs and repository links | Produced artifact and optional repository |
| `CONTRIBUTED_TO`, `SUPERVISED`, `REVIEWED` | Participants, assignments and reviews | Governed participation |
| `BELONGS_TO`, `USES` | Verified classifications | Research area and technology evidence |
| `RELATED_TO`, `EXTENDS`, `INSPIRED_BY` | Research relationships | Similarity or lineage |
| `PRODUCED`, `PUBLISHED_AS`, `RECEIVED` | Outputs, publications and recognition | Result and achievement relationships |

Neo4j is mandatory V1 infrastructure but remains a rebuildable projection.

### 8.2 pgvector projection

- Store embeddings for authorized document chunks and metadata records.
- Retain model identifier, text hash and chunking version.
- Apply visibility filters before ranking results.
- Regenerate indexes when models or chunking policy change.

## 9. Provenance and AI-derived data

Derived records use the following fields where applicable:

| Field | Meaning |
|---|---|
| `source_kind` | Manual, extraction, semantic inference, provider or import |
| `source_reference` | Page/span, record, response or job identifier |
| `confidence` | Optional confidence for candidate or inferred values |
| `processor_version` | Extractor, embedding, rule engine or classifier version |
| `provider`, `model` | AI or integrity provider identity |
| `policy_version` | Prompt or institutional policy version |
| `validation_state` | `UNVERIFIED`, `VERIFIED` or `REJECTED` |
| `verified_by`, `verified_at` | Human validation evidence |

## 10. Visibility and governance

| Visibility | Access |
|---|---|
| `RESTRICTED` | Explicit authorized principals only |
| `RESEARCH_TEAM` | Participants, assigned staff and governance roles |
| `DEPARTMENT` | Authorized members of the owning department |
| `UNIVERSITY` | Authenticated members subject to resource rules |
| `PUBLIC` | Only through an approved PublicationRecord |

Authorization occurs before semantic retrieval, graph traversal, file download and public projection. Important decisions are auditable, and external credentials never appear in domain records.

## 11. Events, notifications and integrations

### 11.1 Core events

- `PROPOSAL_SUBMITTED`, `PROPOSAL_DECIDED`
- `SUPERVISOR_ASSIGNED`, `WORKFLOW_TRANSITIONED`
- `SUBMISSION_UPLOADED`, `COMPLIANCE_READY`, `SIMILARITY_REPORT_READY`
- `CORRECTIONS_REQUESTED`, `FINAL_REPORT_APPROVED`
- `PUBLICATION_REQUESTED`, `PUBLICATION_APPROVED`, `EMBARGO_EXPIRED`
- `COLLABORATION_REQUESTED`, `RECOGNITION_GRANTED`, `REPOSITORY_SYNC_FAILED`

A domain event is an immutable fact; a notification is a user-specific message. A transactional outbox supports reliable projection, notification and integration processing.

### 11.2 Integration treatment

| Integration | V1 position | Domain treatment |
|---|---|---|
| GitHub | Adapter implemented; optional per software output | Cached enrichment through `RepositoryLink` |
| Crossref | Recommended | Attributed scholarly metadata and matches |
| ORCID | Optional | External identity link; institutional identity remains authoritative |
| Local/cloud LLM | Configurable | `AIAnalysisReport` through AI Gateway |
| External integrity | Optional institutional service | Evidence mapped to `SimilarityReport` |
| Email/storage | Replaceable infrastructure | Delivery/storage adapters; state remains authoritative in PostgreSQL |

## 12. Migration and compatibility

| Legacy concept | Revised concept |
|---|---|
| `Project` | `ResearchWork(type=BSC_PROJECT)` |
| `Student` | Researcher capability plus `ResearchParticipant` |
| `ProjectDocument` | `ResearchOutput` and/or `SubmissionVersion` according to purpose |
| `ProjectRelationship` | `ResearchRelationship` between ResearchWorks |
| `ProjectEvaluation` | `AcademicReview` or governed evaluation record |
| Public visibility flag | `PublicationRequest` plus `PublicationRecord` |

Historical import begins with synthetic/anonymized seed data and a verified departmental pilot. Source identifiers, original files, checksums and provenance are retained throughout migration.
