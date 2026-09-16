# ResearchMAP — Technical Architecture

**Document:** Workstream D
**Scope:** Revised V1 architecture baseline

## 1. Architecture drivers and decisions

| Driver | V1 decision |
|---|---|
| BSc delivery scope | Modular monolith rather than microservices |
| Authoritative transactions | PostgreSQL |
| Semantic retrieval | pgvector in PostgreSQL |
| Research relationships | Mandatory Neo4j rebuildable projection |
| Long-running analysis | Separate background worker |
| File evidence | Local or S3-compatible document storage |
| External services | Provider adapters behind an Integration Layer |
| AI portability | Provider-independent AI Gateway |
| Public safety | Separate public publication projection |
| Local reproducibility | Docker Compose |

## 2. System context

```mermaid
flowchart TB
    R[Researchers] --> RM[ResearchMAP]
    S[Supervisors and reviewers] --> RM
    F[Faculty and administrators] --> RM
    P[Public users] --> RM
    RM --> GH[GitHub]
    RM --> CR[Crossref]
    RM --> OR[ORCID]
    RM --> AI[Local or cloud AI]
    RM --> IP[Optional integrity provider]
```

External systems are optional integrations. ResearchMAP remains the owner of institutional identity, workflows, decisions, visibility and publication state.

## 3. Logical architecture

```mermaid
flowchart TB
    UI[React institutional UI] --> API[FastAPI modular monolith]
    PUB[React public portal] --> API
    API --> WORKER[Background worker]
    API --> PG[(PostgreSQL and pgvector)]
    API --> NEO[(Neo4j)]
    API --> STORE[(Document storage)]
    API --> INT[Integration Layer]
    WORKER --> PG
    WORKER --> NEO
    WORKER --> STORE
    WORKER --> INT
```

## 4. Module boundaries

| Module | Responsibility |
|---|---|
| Identity and Organization | Users, roles, faculties, departments and researcher profiles |
| Research Lifecycle | Proposals, ResearchWorks, participants and workflow state |
| Documents and Submissions | Outputs, submissions, versions, file metadata and ingestion |
| Review and Supervision | Assignments, feedback, corrections and academic decisions |
| Quality and Integrity | Standards, compliance, similarity and AI-risk evidence |
| Research Knowledge | Taxonomies, semantic retrieval, graph, lineage and coverage |
| Publication | Requests, approvals, embargoes and public projection |
| Collaboration and Recognition | Requests, continuation and verified achievements |
| Notifications | In-app messages, preferences and optional email delivery |
| Governance and Audit | Authorization policies, audit records and provenance |
| Integration Layer | GitHub, Crossref, ORCID, LLM, integrity, email and storage adapters |

### Dependency rule

Modules interact through application services, stable interfaces and domain events. They do not directly update another module's tables. Provider-specific SDKs remain inside adapters.

## 5. Persistence architecture

### PostgreSQL

Authoritative for identity, organization, ResearchWorks, workflows, submissions, reviews, reports, publication, notifications and audit.

### pgvector

Stores versioned embeddings beside authorization metadata. It is a derived semantic projection and can be rebuilt.

### Neo4j

Stores research knowledge relationships and lineage. Projection writes are idempotent and use stable PostgreSQL identifiers.

### Document storage

Stores immutable originals and selected normalized/extracted artifacts. PostgreSQL retains storage key, checksum, content type, size, uploader and version linkage.

## 6. Submission processing

```mermaid
flowchart TB
    A[API accepts upload] --> B[Validate and store original]
    B --> C[Create SubmissionVersion]
    C --> D[Queue background jobs]
    D --> E[Extract and analyze]
    E --> F[Persist reports and candidates]
    F --> G[Notify reviewer]
    G --> H[Update authorized projections]
```

Processing jobs are independently retryable. Original file acceptance and version creation are not rolled back because an optional downstream provider fails.

## 7. API and integration boundaries

- REST resources use `/api/v1` and plural nouns.
- Endpoints are resource-oriented and paginated.
- Idempotency keys protect retried creation/upload commands where relevant.
- Authorization is enforced in application services, not only route handlers or UI.
- Outbound integrations use provider interfaces, timeouts and health isolation.
- Webhooks, if added, require signature verification and replay protection.

### Integration interfaces

- `RepositoryProvider`
- `ScholarlyProvider`
- `ResearchIdentityProvider`
- `LLMProvider`
- `SimilarityProvider`
- `AIIntegrityProvider`
- `NotificationProvider`
- `StorageProvider`

## 8. Security and trust boundaries

```mermaid
flowchart TB
    I[Internal records] --> G[Publication governance]
    G --> P[Public projection]
    I --> A[Authorized institutional retrieval]
    I --> X[Policy-controlled external providers]
```

### Controls

- authentication plus role, organizational scope and resource assignment;
- authorization before database, vector, graph and file retrieval;
- immutable submission versions and append-only decision history;
- audit of approvals, corrections, standards and publication changes;
- secrets stored outside application records and logs;
- malware/type/size validation on uploads;
- checksum verification and safe storage keys;
- public endpoints read PublicationRecords only;
- external AI use disabled for sensitive documents unless policy permits.

## 9. Events and notifications

```mermaid
flowchart TB
    T[Authoritative transaction] --> D[Domain event]
    T --> O[Outbox event]
    O --> N[Notification]
    O --> P[Projection update]
    N --> I[In-app delivery]
    N --> E[Optional email]
```

The transactional outbox provides reliable asynchronous work without introducing a distributed event-streaming platform. Event facts remain separate from recipient-specific notification state.

## 10. Deployment architecture

### Local/demo Docker Compose services

- `frontend`
- `api`
- `worker`
- `postgres` with pgvector
- `neo4j`
- local object/document storage

A lightweight queue may use PostgreSQL initially; Redis can be introduced only if the selected worker requires it or measurements justify it.

### Production/pilot evolution

The same containers may be deployed behind a reverse proxy with managed PostgreSQL, secured Neo4j and S3-compatible storage. This is an evolution of the modular monolith, not a mandatory microservice migration.

## 11. Performance and resilience

| Concern | V1 treatment |
|---|---|
| List/search latency | Database indexes, pagination and bounded result sets |
| Document analysis | Background jobs with explicit status and retry |
| Provider outage | Timeout, retry budget, circuit/health state and graceful degradation |
| Duplicate jobs | Idempotency keys and unique processor/version constraints |
| Graph/vector drift | Outbox processing, reconciliation jobs and full rebuild command |
| Large files | Streaming upload and configured size/type limits |
| Public traffic | Read-only public projection and cache-safe responses |

## 12. Testing and observability

### Test layers

- domain unit tests for workflow, authorization and publication rules;
- database integration tests for constraints and transactions;
- API contract tests for success and denial paths;
- worker tests for retry and idempotency;
- provider-adapter contract tests with fakes;
- search/graph authorization tests;
- end-to-end lifecycle, correction and publication journeys;
- restore and projection-rebuild drills.

### Observability

- structured logs with request/job correlation IDs;
- request and job duration, failure and retry metrics;
- queue depth and projection-lag metrics;
- provider latency and error rates without sensitive payloads;
- audit events for material academic and publication actions.

## 13. Repository structure target

```text
backend/
  app/
    modules/
      identity/
      research_lifecycle/
      documents/
      review/
      quality_integrity/
      research_knowledge/
      publication/
      collaboration_recognition/
      notifications/
      governance/
      integrations/
    shared/
  tests/
frontend/
  src/
    features/
    public/
infra/
  docker/
docs/
```

## 14. Architecture decisions and evolution

| Decision | Rationale |
|---|---|
| Modular monolith | Lowest operational complexity while preserving clear module boundaries |
| ResearchWork aggregate | Supports multiple research types without duplicating lifecycle logic |
| PostgreSQL authority | Transactional integrity and auditable state |
| Rebuildable Neo4j/pgvector | Specialized retrieval without split authority |
| Immutable versions | Traceability and academic governance |
| AI assists, humans decide | Scientific and institutional accountability |
| Public projection | Prevents accidental exposure of internal data |
| Adapters for providers | Avoids vendor lock-in and paid-service dependency |

Microservices, event streaming, generic BPM tooling and Kubernetes are deferred until operational evidence demonstrates a need.
