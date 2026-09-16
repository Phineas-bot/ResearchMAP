# ResearchMAP — Implementation Backlog and Delivery Plan

**Scope:** Revised V1 architecture baseline
**Planning model:** dependency-ordered increments, not calendar estimates

## 1. Planning assumptions

- One React application serves institutional experiences and the public portal.
- One FastAPI modular monolith contains explicit module boundaries.
- One background worker handles document and projection jobs.
- PostgreSQL is authoritative; pgvector and Neo4j are mandatory V1 projections.
- Docker Compose is the development and demonstration baseline.
- Core workflows must operate without paid or optional providers.
- Seed data may be synthetic/anonymized until an authorized pilot dataset exists.

## 2. Definition of Done

A backlog item is complete only when:

- acceptance criteria and denial paths pass;
- authorization is enforced server-side;
- schema migration and rollback/forward strategy are reviewed;
- unit/integration/API tests exist at the appropriate level;
- audit/provenance requirements are satisfied;
- errors and asynchronous states are observable;
- user-facing states include loading, empty, failure and retry behaviour;
- documentation/contracts are updated; and
- no optional provider is required for unrelated core workflows.

## 3. Epic map

| Epic | Capability | Priority |
|---|---|---:|
| E1 | Platform foundation, identity and organization | Must |
| E2 | Research proposals and overlap evidence | Must |
| E3 | ResearchWork lifecycle, workflows and supervision | Must |
| E4 | Outputs, submissions and immutable versions | Must |
| E5 | Ingestion and automatic metadata extraction | Must |
| E6 | Standards, compliance and academic review | Must |
| E7 | Internal similarity and integrity evidence | Must |
| E8 | Semantic discovery and Neo4j knowledge graph | Must |
| E9 | Coverage Explorer, recognition and collaboration | Must |
| E10 | Publication governance and public portal | Must |
| E11 | Notifications, audit and operational governance | Must |
| E12 | GitHub and provider integrations | Must/configurable |
| E13 | AI Gateway and assistive features | Must/configurable |
| E14 | Historical import, evaluation and hardening | Must |

## 4. Prioritized backlog

### E1 — Platform foundation

| ID | Story | Acceptance summary |
|---|---|---|
| US-001 | Run V1 through Docker Compose | Frontend, API, worker, PostgreSQL/pgvector, Neo4j and storage start reproducibly |
| US-002 | Model faculties, departments, users and roles | Migrations, seed data and constraints pass |
| US-003 | Authenticate institutional users | Current-user context and safe local development mode work |
| US-004 | Enforce resource authorization | Unit/integration tests cover role, scope, assignment and visibility |
| US-005 | Establish modular backend structure | Modules communicate through services/interfaces, not cross-table writes |

### E2 — Proposals

| ID | Story | Acceptance summary |
|---|---|---|
| US-010 | Draft and version proposal | Earlier versions remain accessible and unchanged |
| US-011 | Submit proposal | Valid transition creates event and review queue item |
| US-012 | Generate overlap evidence | Related authorized work, excerpts and model/corpus version are shown |
| US-013 | Review proposal | Approve/reject/revise is authorized and audited |

### E3 — Research lifecycle

| ID | Story | Acceptance summary |
|---|---|---|
| US-020 | Create ResearchWork from approved proposal | Research type, owner, department and provenance are retained |
| US-021 | Configure versioned workflow templates | BSc, Master's and faculty templates are seeded |
| US-022 | Execute workflow transition | Invalid role/state returns denial; valid transition appends history |
| US-023 | Manage participation and supervision | Contribution and assignment history remain traceable |
| US-024 | Show role-aware lifecycle dashboard | Counts link to authorized underlying records |

### E4 — Outputs and submissions

| ID | Story | Acceptance summary |
|---|---|---|
| US-030 | Manage typed ResearchOutputs | Thesis/article/dataset/software metadata supported |
| US-031 | Create governed Submission | Requirement is connected to ResearchWork/workflow stage |
| US-032 | Upload immutable SubmissionVersion | Checksum, uploader, time and version cannot be edited |
| US-033 | Review version history | Corrections visibly create a new version |

### E5 — Ingestion and extraction

| ID | Story | Acceptance summary |
|---|---|---|
| US-040 | Validate and extract uploaded document | Status and failure reasons are visible |
| US-041 | Store normalized text and chunks | Source page/span and text hashes are retained |
| US-042 | Generate metadata candidates | Confidence/source evidence displayed; no silent authoritative write |
| US-043 | Validate extracted candidates | Authorized accept/reject action records validator and time |

### E6 — Compliance and review

| ID | Story | Acceptance summary |
|---|---|---|
| US-050 | Manage StandardProfile versions | Used versions cannot be edited |
| US-051 | Run deterministic compliance checks | Findings identify rule, outcome and evidence |
| US-052 | Review exact submission version | Reviewer sees file, version and separate evidence panels |
| US-053 | Request corrections or approve | Decision is authorized, audited and updates workflow |

### E7 — Similarity and integrity

| ID | Story | Acceptance summary |
|---|---|---|
| US-060 | Generate internal similarity report | Matched sources/spans and corpus version are retained |
| US-061 | Exclude same-version/template noise | Rules are configurable and tested |
| US-062 | Integrate optional external provider | Failure does not block internal report or academic review |
| US-063 | Keep AI-risk evidence separate | No combined cheating score or automatic misconduct decision |

### E8 — Knowledge and discovery

| ID | Story | Acceptance summary |
|---|---|---|
| US-070 | Create pgvector semantic index | Index records model, chunking and visibility metadata |
| US-071 | Implement hybrid authorized search | Metadata/vector results are scoped before ranking |
| US-072 | Project verified records to Neo4j | Idempotent handlers and full rebuild are demonstrated |
| US-073 | Explore related work and lineage | Graph result respects access and explains relationships |

### E9 — Coverage, recognition and collaboration

| ID | Story | Acceptance summary |
|---|---|---|
| US-080 | Explore coverage counts/trends | Drill-down reconciles with authoritative SQL records |
| US-081 | Grant verified recognition | Evidence/verifier recorded; independent of grades/stars |
| US-082 | Request collaboration/continuation | Request, review and decision workflow works without chat |

### E10 — Publication and public portal

| ID | Story | Acceptance summary |
|---|---|---|
| US-090 | Request output publication | Metadata/full-text/embargo choices are explicit |
| US-091 | Review publication request | Authorized approval/rejection records rationale |
| US-092 | Build PublicationRecord projection | Only approved fields/files are copied to public view |
| US-093 | Search/view public research | No internal submissions, reviews or integrity data leak |
| US-094 | Apply embargo and withdrawal | Transitions are time-aware and audited |

### E11 — Notifications and audit

| ID | Story | Acceptance summary |
|---|---|---|
| US-100 | Persist domain events and outbox | Transaction and event cannot diverge silently |
| US-101 | Receive in-app notifications | Deep link, read/unread and recipient rules work |
| US-102 | Configure optional channels | Preferences affect delivery, not authoritative events |
| US-103 | Inspect audit history | Material actions are searchable by authorized governance users |

### E12/E13 — Integrations and AI

| ID | Story | Acceptance summary |
|---|---|---|
| US-110 | Link/sync GitHub for software output | Cache survives provider outage and does not imply academic quality |
| US-111 | Retrieve Crossref literature | Results remain external and attributed |
| US-112 | Link optional ORCID | Institutional identity stays authoritative |
| US-120 | Implement AI Gateway | Local/cloud provider swap does not change domain contracts |
| US-121 | Generate summaries/classifications | Provider/model/policy provenance stored |
| US-122 | Enforce external-AI policy | Sensitive document can be restricted to local/disabled mode |

### E14 — Import, evaluation and hardening

| ID | Story | Acceptance summary |
|---|---|---|
| US-130 | Import staged historical batch | Provenance, duplicate resolution and validation precede commit |
| US-131 | Evaluate retrieval and extraction | Metrics and labelled evaluation set are reproducible |
| US-132 | Run backup/restore and rebuild drill | PostgreSQL restore plus Neo4j/vector rebuild succeeds |
| US-133 | Complete security/accessibility review | Critical findings resolved or explicitly accepted |

## 5. Dependency-ordered delivery increments

| Increment | Outcome / exit gate |
|---|---|
| I1 — Foundation | Compose stack, modules, identity, organizations and authorization tests |
| I2 — Research lifecycle | Proposal → approval → ResearchWork → workflow/supervision works |
| I3 — Evidence base | Immutable submissions, storage and ingestion pipeline work |
| I4 — Quality review | Standards, compliance and human correction/approval cycle works |
| I5 — Integrity | Internal similarity evidence is explainable and separate from decisions |
| I6 — Knowledge | pgvector search and Neo4j lineage are authorized and rebuildable |
| I7 — Institutional value | Coverage, recognition, collaboration and GitHub enrichment work |
| I8 — Publication | Approval, embargo, public projection and portal work safely |
| I9 — AI and scholarly enrichment | Gateway/Crossref operate with provenance and graceful degradation |
| I10 — Hardening | Import pilot, evaluation, recovery, security and accessibility gates pass |

An increment is not tied to a fixed number of days. Work advances when its exit gate passes.

## 6. Milestone gates

| Gate | Required evidence |
|---|---|
| G1 — Authoritative core | ResearchWork and workflow state are transactional and authorized |
| G2 — Immutable evidence | Version upload, checksum and correction history pass |
| G3 — Human-controlled review | Reports remain separate and only review changes academic state |
| G4 — Rebuildable intelligence | Search/graph rebuild and reconciliation pass |
| G5 — Safe publication | Public contract proves internal data cannot leak |
| G6 — Demonstration readiness | End-to-end journeys, seed data, recovery and observability pass |

## 7. Testing and evaluation backlog

- workflow state-machine property and authorization tests;
- file validation, checksum, immutability and retention tests;
- row/resource-level negative-access tests;
- search and graph leakage tests;
- background-job idempotency and retry tests;
- provider timeout/outage tests;
- publication embargo/withdrawal boundary tests;
- semantic retrieval and extraction evaluation;
- Coverage Explorer reconciliation tests;
- backup/restore and projection rebuild drills;
- keyboard, screen-reader labels, focus and responsive checks.

## 8. Risk register and contingency rules

| Risk | Control | Allowed scope reduction |
|---|---|---|
| Workflow complexity grows | Fixed versioned templates, no generic designer | Seed fewer templates, preserve domain design |
| Compliance rules expand | Demonstrate a representative deterministic subset | Defer low-value rule types |
| External provider unavailable | Adapters, local core and cached metadata | Demonstrate with fake/sandbox provider |
| Similarity evaluation lacks corpus | Authorized/synthetic benchmark set | Limit claims; preserve evidence workflow |
| Public portal threatens privacy | Separate projection and contract tests | Metadata-only publication first |
| AI quality is unstable | Provenance, local/off switch and human validation | Reduce AI tasks; never remove core workflows |
| Neo4j/pgvector drift | Outbox, reconciliation and rebuild commands | Reduce advanced ranking, keep rebuildability |

Mandatory V1 concepts—Neo4j, pgvector discovery, Coverage Explorer, recognition, collaboration requests, GitHub adapter, automatic extraction, notifications and Docker Compose—are not contingency cuts.

## 9. Post-V1 extensions

- more repository and scholarly providers;
- richer research analytics;
- broader standards libraries;
- advanced workflow configuration;
- DOI/repository deposit integrations;
- full journal/peer-review workflow; and
- distributed deployment only when measured demand requires it.
