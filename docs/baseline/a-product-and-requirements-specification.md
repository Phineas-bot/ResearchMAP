# ResearchMAP — Product and Requirements Specification

**Document:** Workstream A
**Scope:** Revised V1 architecture baseline
**Status:** Architecture-ready requirements

## Contents

1. Product definition
2. Outcomes and scope
3. Stakeholders and actors
4. Functional requirements
5. Key journeys
6. Non-functional requirements
7. V1 boundary
8. Acceptance measures
9. Assumptions, risks and open decisions

## 1. Product definition

ResearchMAP is an institutional research lifecycle, quality-assurance, discovery and controlled-publication platform. It supports BSc projects, Master's theses, faculty research and other governed research outputs.

The central product concept is `ResearchWork`, not a student-only `Project`. A ResearchWork connects a proposal, workflow, participants, supervision, submissions, reviews, outputs, knowledge relationships and publication decisions.

### Product principle

> Every approved research work should become governed institutional knowledge that later researchers can discover, evaluate, extend, differentiate from or collaborate on.

## 2. Outcomes and scope

### 2.1 Intended outcomes

- Manage research from proposal through completion.
- Improve supervisor, department and faculty oversight.
- Preserve immutable submission and decision histories.
- Support standards compliance and academic-integrity review.
- Make authorized research discoverable through semantic and graph search.
- Reveal research coverage, trends, lineage and continuation opportunities.
- Publish approved outputs without exposing internal records.

### 2.2 Product scope

```mermaid
flowchart TB
    R[Research lifecycle] --> A[Institutional archive]
    Q[Quality and integrity] --> A
    A --> D[Internal discovery and analytics]
    A --> P[Controlled public publication]
```

## 3. Stakeholders and actors

| Actor | Primary responsibilities |
|---|---|
| Researcher | Propose research, participate in a ResearchWork, upload submissions and manage outputs |
| Supervisor | Guide assigned work, review versions and request corrections |
| Reviewer / Examiner | Review authorized submissions and evidence; record academic decisions *(Superseded by RM-100: the Supervisor role now examines; see [V1 implementation policies §1.4](../product/v1-implementation-policies.md#14-supervisors-also-examine).)* |
| Department Coordinator | Review proposals, assign supervisors and oversee departmental workflows |
| Faculty Administrator / Dean | Govern standards, escalations, final approvals and publication policy |
| Research Administrator | Import historical work, validate metadata and curate taxonomies |
| System Administrator | Configure identity, roles, providers and platform settings |
| Public User | Search and view approved PublicationRecords only |

One person may hold several capabilities. Authorization depends on role, organizational scope, assignment and resource state.

## 4. Functional requirements

### FR-01 — Identity and organization

- Represent faculties, departments, users, researcher profiles and role assignments.
- Support institutional authentication and configurable local development authentication.
- Enforce resource-level permissions in backend services.

### FR-02 — Proposals and overlap support

- Researchers can draft, version and submit proposals.
- Authorized staff can approve, reject or request revision.
- The system can retrieve and explain related institutional research.
- Similarity evidence cannot approve or reject a proposal automatically.

### FR-03 — Research lifecycle

- Proposal approval creates or links a `ResearchWork`.
- Research types include `BSC_PROJECT`, `MASTERS_THESIS` and `FACULTY_RESEARCH`.
- Each ResearchWork uses a versioned workflow template.
- Authorized transitions record actor, decision, comments and timestamp.

### FR-04 — Participation and supervision

- ResearchWorks support individual or group participation.
- Supervisor, reviewer and examiner assignments retain role and date history.
- Dashboards expose only work within the user's authorized scope.

### FR-05 — Documents, submissions and outputs

- Researchers upload governed submissions as immutable `SubmissionVersion` records.
- Corrections create a new version rather than overwriting evidence.
- Research outputs may include theses, articles, datasets, software and presentations.
- Files retain checksum, uploader, upload time, type and storage provenance.

### FR-06 — Standards and compliance

- Authorized administrators configure versioned `StandardProfile` rules.
- The system checks structure, formatting, required sections and references.
- Findings identify the rule, evidence and standard version used.
- Compliance evidence supports but does not replace academic review.

### FR-07 — Integrity evidence

- V1 provides internal institutional similarity analysis.
- Optional external providers may enrich a `SimilarityReport`.
- Experimental AI-authorship risk, if enabled, is stored separately.
- The system never converts a score into an automatic misconduct decision.

### FR-08 — Academic review

- Authorized reviewers can approve, request corrections or escalate.
- Reviews reference the exact SubmissionVersion and supporting reports.
- Decisions and material changes are auditable.

### FR-09 — Knowledge and discovery

- Search combines metadata filters, semantic similarity and graph evidence.
- Authorization is applied before retrieval and graph rendering.
- Users can explore related work, research areas, technologies and lineage.
- Neo4j and pgvector are rebuildable from authoritative records.

### FR-10 — Coverage, recognition and collaboration

- Coverage Explorer presents verified counts and trends with drill-down evidence.
- Recognition records verified institutional achievement, distinct from grades and popularity.
- Collaboration requests support request, review and decision states without becoming a chat platform.

### FR-11 — AI assistance

- A provider-independent AI Gateway supports metadata extraction, summarization, classification and explanation.
- AI output records provider, model, prompt/policy version and provenance.
- Sensitive documents are sent externally only when policy allows.
- The platform remains usable when AI providers are disabled.

### FR-12 — Publication and public portal

- Completion does not automatically make a ResearchWork public.
- Authorized staff approve a selected ResearchOutput for metadata-only, full-text or embargoed release.
- Public endpoints read only approved `PublicationRecord` projections.
- Embargo expiry and withdrawal are audited transitions.

### FR-13 — Integrations

- GitHub enrichment is implemented for software outputs but optional per ResearchWork.
- Crossref is recommended; ORCID is optional.
- LLM, integrity, email and storage providers use replaceable adapters.
- External data remains attributed and non-authoritative unless explicitly validated.

### FR-14 — Notifications and audit

- In-app notifications are mandatory V1 functionality.
- Notifications include deep links and read/unread state.
- Email is optional for selected events.
- Immutable domain events remain separate from user-specific delivery state.

## 5. Key journeys

### 5.1 New research

```mermaid
flowchart TB
    A[Draft proposal] --> B[Submit]
    B --> C[Overlap evidence]
    C --> D[Authorized review]
    D -->|Approve| E[Create ResearchWork]
    D -->|Revise| A
```

### 5.2 Submission and review

```mermaid
flowchart TB
    A[Upload version] --> B[Validate and store]
    B --> C[Background analysis]
    C --> D[Evidence reports]
    D --> E[Human review]
    E -->|Correct| A
    E -->|Approve| F[Workflow transition]
```

### 5.3 Controlled publication

```mermaid
flowchart TB
    A[Completed ResearchWork] --> B[Select output]
    B --> C[Publication request]
    C --> D[Authorized decision]
    D -->|Approve| E[PublicationRecord]
    E --> F[Public portal]
```

## 6. Non-functional requirements

| Area | Requirement |
|---|---|
| Security | Server-side RBAC plus resource, assignment and visibility checks |
| Privacy | Private research cannot enter public, semantic or graph results without authorization |
| Traceability | Immutable versions, decision history, audit records and provenance |
| Availability | Core lifecycle works without optional external providers |
| Performance | Paginated list endpoints; indexed metadata search; background document processing |
| Rebuildability | Neo4j and pgvector projections can be regenerated from PostgreSQL and stored documents |
| Accessibility | Keyboard operation, labelled controls, readable contrast and responsive layouts |
| Portability | Docker Compose provides a reproducible local and demonstration environment |
| Maintainability | Modular-monolith boundaries and provider interfaces prevent vendor coupling |

## 7. V1 boundary

### Core V1

- identity, organization and authorization;
- proposals, ResearchWorks and simple versioned workflows;
- supervision and governance dashboards;
- immutable submissions and research outputs;
- basic compliance and internal similarity;
- metadata extraction, semantic search and Neo4j graph;
- Coverage Explorer, recognition and collaboration requests;
- publication approval, embargo and public portal;
- AI Gateway assistance;
- notifications, audit, GitHub adapter and Docker Compose.

### Optional or configurable in V1

- Crossref and ORCID;
- local or cloud LLM provider;
- external integrity provider;
- email notifications; and
- S3-compatible storage.

### Explicitly outside V1

- full journal and peer-review management;
- DOI registration;
- universal web plagiarism crawling;
- automatic grading or misconduct decisions;
- real-time collaborative editing or chat;
- generic BPM/workflow designer;
- microservices and event-streaming infrastructure.

## 8. Acceptance measures

| Outcome | V1 evidence |
|---|---|
| Governed lifecycle | A proposal can progress through an assigned workflow to completion with audit history |
| Traceable correction | A correction creates a new immutable version while earlier evidence remains available |
| Explainable quality | Compliance and similarity reports expose findings and sources separately |
| Authorized discovery | Unauthorized work never appears in search, graph or file responses |
| Rebuildable knowledge | Vector and graph projections can be rebuilt without changing authoritative data |
| Controlled publication | Only approved projections are visible through public endpoints |
| Resilient integrations | Core workflows continue when optional providers are unavailable |

## 9. Assumptions, risks and open decisions

| Item | Baseline / required decision |
|---|---|
| Institutional standards | Confirm first faculty/department rule set for the demonstration |
| Workflow templates | Confirm exact BSc, Master's and faculty stages |
| Publication authority | Confirm approving role, withdrawal and embargo policies |
| External integrity | Confirm whether the institution provides commercial-service access |
| AI-authorship risk | Experimental only; decide whether to demonstrate it in V1 |
| Public metadata | Confirm which fields may be exposed |
| Historical import | Use a verified, anonymized pilot dataset before wider migration |
