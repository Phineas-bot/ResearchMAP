**RESEARCHMAP**

**Engineering Artifact 5 of 5**

**Implementation Backlog & Sprint Plan**

Epics, user stories, acceptance criteria, dependencies and risk-first development sequence

Engineering baseline v1.1 (revised V1 scope) | 23 August 2026

# Contents

| **01** | Planning assumptions               |
| ------ | ---------------------------------- |
| **02** | Definition of Done                 |
| **03** | Epic map                           |
| **04** | Prioritized backlog                |
| **05** | Reference sprint plan              |
| **06** | Milestone gates                    |
| **07** | Testing and evaluation backlog     |
| **08** | Risk register and contingency cuts |
| **09** | Post-V1 extensions                 |

10 Locked V1 scope revision

# 1\. Planning assumptions

- One primary student developer; supervisor feedback at normal academic checkpoints.
- Reference plan uses 12 one-week development sprints plus Sprint 0. It can be compressed by merging adjacent sprints, but the approved V1 feature set is not treated as optional.
- V1 targets one department and approximately 50-300 project records.
- All core AI/semantic features use free/open-source local models; no paid API is a critical dependency.
- Architecture is a Dockerized modular monolith: React/TypeScript + FastAPI + PostgreSQL/pgvector + mandatory Neo4j projection from the V1 baseline.
- A vertical slice is prioritized over broad partially-working features.

# 2\. Definition of Done

- Acceptance criteria pass.
- Authorization enforced server-side, not only hidden in UI.
- Unit/integration tests added for business rule or endpoint.
- Migration/schema changes versioned.
- API documented in OpenAPI.
- Error/loading/empty states handled in UI.
- No paid service required for normal operation.
- Feature demonstrable with seeded dataset.

# 3\. Epic map

| **Epic** | **Name**                       | **Outcome**                                                                                            | **Priority** |
| -------- | ------------------------------ | ------------------------------------------------------------------------------------------------------ | ------------ |
| E1       | Foundation & Identity          | Repository, environments, DB migrations, auth, RBAC, departments/users.                                | MUST         |
| E2       | Research Catalogue             | Project CRUD/read model, members, supervisors, areas, technologies, documents.                         | MUST         |
| E3       | Ingestion & Validation         | File upload, text extraction, metadata suggestions, human validation, provenance.                      | MUST         |
| E4       | Semantic Discovery             | Embeddings, pgvector, hybrid search, filters, evidence.                                                | MUST         |
| E5       | Proposal Intelligence          | Proposal revisions, overlap analysis, match report, human review.                                      | MUST         |
| E6       | Knowledge Graph & Lineage      | Relationship model, Neo4j projection, graph/lineage API and UI.                                        | MUST         |
| E7       | Lecturer Relevance             | Research profile and evidence-based supervisor relevance.                                              | MUST         |
| E8       | Analytics & Recognition        | Research trends, continuation metrics, official evaluation/recognition.                                | MUST         |
| E9       | Repository & Collaboration     | Repository links, continuation status, collaboration requests.                                         | MUST         |
| E10      | Quality, Security & Evaluation | Audit, test hardening, performance, usability/IR evaluation, deployment.                               | MUST         |
| E11      | Notifications                  | Domain-event-driven in-app notifications, preferences, real-time updates and selective email delivery. | MUST         |

# 4\. Prioritized backlog

| **Story**  | **Epic** | **User story**                                                                  | **Acceptance summary**                                                               | **P** | **Depends** |
| ---------- | -------- | ------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ | ----- | ----------- |
| US-001     | E1       | As a user, I can sign in and receive role-scoped access.                        | Auth success/failure; server-side role checks; /me returns scopes.                   | MUST  | \-          |
| US-002     | E1       | As admin, I can seed/manage departments and user roles.                         | CRUD restricted; audit role changes.                                                 | MUST  | US-001      |
| US-010     | E2       | As user, I can browse/filter project catalogue.                                 | Filters by year/area/tech/dept; visibility enforced.                                 | MUST  | US-001      |
| US-011     | E2       | As user, I can open a canonical project page.                                   | Title, abstract, members, supervisor, taxonomy, status displayed.                    | MUST  | US-010      |
| US-012     | E2       | As owner/admin, I can attach report and repository metadata.                    | File checksum; type/size validation; access policy stored.                           | MUST  | US-011      |
| US-020     | E3       | As research admin, I can create an ingestion job from a historical file.        | Job persists; file stored; queued/running/failed/succeeded states.                   | MUST  | US-012      |
| US-021     | E3       | As research admin, I can validate extracted fields.                             | Source/confidence shown; corrections saved; approval creates project.                | MUST  | US-020      |
| US-030     | E4       | As user, I can semantic-search prior projects.                                  | Local embedding model; top-K <~2s target on dataset; authorization applied.          | MUST  | US-010      |
| US-031     | E4       | As user, I can see why a result matched.                                        | Hybrid component scores/evidence displayed.                                          | MUST  | US-030      |
| US-040     | E5       | As student, I can create/version a proposal.                                    | Title+abstract required; content edit increments revision.                           | MUST  | US-001      |
| US-041     | E5       | As student, I can analyze proposal overlap.                                     | Top matches + categories + evidence persisted by revision.                           | MUST  | US-030,040  |
| US-042     | E5       | As reviewer, I can record a human proposal decision.                            | Rationale + actor + timestamp audited; no auto decision.                             | MUST  | US-041      |
| US-050     | E6       | As curator, I can create/verify project relationships.                          | EXTENDS/RELATED_TO etc.; inferred vs verified distinguished.                         | MUST  | US-011      |
| US-051     | E6       | As user, I can explore project lineage.                                         | Authorized graph; depth/filter controls; canonical project navigation.               | MUST  | US-050      |
| US-060     | E7       | As student, I can see relevant lecturers with evidence.                         | Based on research/supervision history; no quality ranking claim.                     | MUST  | US-030,050  |
| US-070     | E8       | As coordinator, I can view research trends by year/area/technology.             | Aggregate counts, filters, drill-down to records.                                    | MUST  | US-010      |
| US-080     | E9       | As project owner, I can mark project open to extension and link repo.           | Continuation status + repository visible per policy.                                 | MUST  | US-011      |
| US-081     | E9       | As student, I can request collaboration.                                        | Request workflow with owner/admin response.                                          | MUST  | US-080      |
| US-090     | E10      | As admin, I can inspect audit trail.                                            | Approval, review, role and metadata changes searchable.                              | MUST  | E1-E6       |
| US-091     | E10      | As researcher, I can evaluate semantic retrieval against keyword baseline.      | Precision@K/Recall/NDCG dataset + reproducible report.                               | MUST  | US-030      |
| US-092     | E10      | As project team, we can deploy reproducibly.                                    | Documented env, migrations, seed, health checks, backup/rebuild path.                | MUST  | E1-E6       |
| **US-071** | E8       | As coordinator, I can explore research coverage by area/year with drill-down.   | Coverage counts/trends trace to underlying projects; no automatic gap-quality claim. | MUST  | US-010      |
| **US-072** | E8       | As authorized staff, I can record and view evidence-backed project recognition. | Recognition type/source/evidence stored separately from popularity.                  | MUST  | US-011      |
| **US-082** | E9       | As project owner/admin, I can synchronize selected GitHub metadata.             | Languages/activity/status cached; core page survives GitHub outage.                  | MUST  | US-080      |
| **US-100** | E11      | As a user, I receive in-app workflow notifications with deep links.             | Unread/read state persists; eligible committed events create notifications.          | MUST  | E1-E9       |
| **US-101** | E11      | As a user, I can configure notification preferences.                            | Per-type in-app/email settings stored and respected.                                 | MUST  | US-100      |

# 5\. Reference sprint plan

| **Sprint**    | **Focus**                        | **Work**                                                                                     | **Exit gate**                                                     |
| ------------- | -------------------------------- | -------------------------------------------------------------------------------------------- | ----------------------------------------------------------------- |
| **Sprint 0**  | Docker foundation                | Repo, Compose, PostgreSQL+pgvector, Neo4j, Mailpit, FastAPI/React skeleton, CI smoke checks. | All containers healthy; migrations run; API/frontend communicate. |
| **Sprint 1**  | Identity + repository core       | RBAC, departments, profiles, projects, taxonomies, visibility.                               | Authorized project CRUD works end-to-end.                         |
| **Sprint 2**  | Documents + automatic extraction | Upload, PyMuPDF/DOCX, OCR fallback, extraction jobs, candidate fields, validation.           | Historical report becomes validated project record.               |
| **Sprint 3**  | Semantic search                  | Embeddings, pgvector, FTS/trigram baseline, hybrid retrieval.                                | Search evaluation dataset produces useful ranked results.         |
| **Sprint 4**  | Proposal intelligence            | Proposal versions, similarity bands, evidence/explainability, reviewer workflow.             | New proposal finds and explains historical overlaps.              |
| **Sprint 5**  | Neo4j graph + lineage            | Projection/outbox, rebuild, graph APIs, Cytoscape.                                           | Verified relationships and lineage survive rebuild.               |
| **Sprint 6**  | Lecturer relevance               | Evidence-based research/supervision matching.                                                | Top-K lecturer candidates show traceable evidence.                |
| **Sprint 7**  | Recognition + Coverage Explorer  | Recognition records, trends, coverage analytics and UI.                                      | Institutional dashboard drills down to source projects.           |
| **Sprint 8**  | GitHub + collaboration           | Repository metadata sync, continuation status, collaboration workflow.                       | Request/decision flow and GitHub cache work without hosting code. |
| **Sprint 9**  | Notification engine              | Domain events/outbox, notification center, preferences, real-time updates, Mailpit email.    | Proposal/collaboration/extraction events notify correct users.    |
| **Sprint 10** | Integration + E2E                | Cross-module polish, Playwright, security/audit, error states.                               | Main defense journey passes automated/manual regression.          |
| **Sprint 11** | Research evaluation              | Precision@K/Recall/NDCG, usability tasks, performance tests.                                 | Thesis metrics reproducible from versioned dataset.               |
| **Sprint 12** | Deployment + defense             | Production Compose, backup/rebuild drill, docs, demo dataset/script.                         | V1 acceptance checklist complete and reproducible.                |

# 6\. Milestone gates

| **Gate**                   | **Definition**                                                        | **Do not proceed if...**                                            |
| -------------------------- | --------------------------------------------------------------------- | ------------------------------------------------------------------- |
| M1 - Canonical data        | Project catalogue + access rules + documents work without AI.         | Core project records are unstable or authorization is only UI-side. |
| M2 - Intelligent retrieval | Semantic + keyword baseline returns traceable ranked results.         | Similarity is opaque/unreliable or restricted records leak.         |
| M3 - Research lifecycle    | Proposal -> analysis -> human review works.                           | Scores are treated as automatic decision.                           |
| M4 - Institutional memory  | Verified project relationships/lineage work and graph is rebuildable. | Neo4j becomes authoritative or graph has no functional use.         |
| M5 - Thesis evidence       | Retrieval and usability evaluation can be reproduced.                 | Only screenshots/demo exist without measurable evaluation.          |

# 7\. Testing and evaluation backlog

- Unit tests: lifecycle transitions, visibility policy, hybrid-score calculation, relation rules.
- Integration tests: auth + project API, ingestion approval, embedding persistence/search, proposal match persistence, graph rebuild.
- Security tests: unauthorized resource access, upload validation, restricted search leakage, role escalation attempts.
- Data quality tests: duplicate taxonomy labels, invalid relationships, missing mandatory project fields.
- Performance tests: semantic top-K on target dataset; graph depth 1-2; ingestion job throughput.
- Research evaluation: labeled query-project relevance set; Precision@5/10, Recall, NDCG vs keyword baseline.
- User evaluation: timed discovery tasks with small participant set if approved by supervisor/institution.

# 8\. Risk register and contingency cuts

| **Risk**                              | **Early mitigation**                                                                                                                                                           | **Cut if schedule slips**                                                                                       |
| ------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------- |
| Historical data unavailable           | Use anonymized/synthetic seed set; define import template early.                                                                                                               | Do not block implementation waiting for full university archive.                                                |
| OCR/extraction unreliable             | Prefer digital PDFs; manual validation is first-class.                                                                                                                         | OCR only as fallback/future work.                                                                               |
| Neo4j integration consumes time       | Model relationships canonically in PostgreSQL, use outbox/rebuild tooling, integrate Neo4j from Sprint 0 infrastructure and implement graph features after core records exist. | Reduce graph layout sophistication, not Neo4j itself.                                                           |
| Lecturer matching hard to validate    | Treat as mandatory V1 but evidence-only; validate using historical supervision Top-K experiments.                                                                              | Reduce matching sophistication before weakening core proposal search; do not remove lecturer relevance from V1. |
| Analytics scope expands               | Limit V1 Coverage Explorer to clear counts/trends/drill-down; avoid speculative research-gap AI.                                                                               | Keep required coverage view; cut secondary charts only.                                                         |
| Collaboration becomes social platform | Keep request/accept/reject workflow only; GitHub handles code collaboration.                                                                                                   | No chat, comments or social feed in V1.                                                                         |

# 9\. Post-V1 extensions

- GitLab support and deeper repository activity analytics beyond the mandatory GitHub V1 integration.
- Real-time discussion/chat, richer team formation and external collaboration marketplace features.
- Cross-department research discovery.
- Publication linking and ORCID-style researcher identifiers.
- Natural-language graph query layer with strict evidence grounding.
- Multi-university federation only as long-term research, not current BSc scope.

# 10\. Locked V1 Scope Revision

- Project Recognition, Research Coverage Explorer, GitHub metadata integration, Collaboration Requests and Automatic Metadata Extraction are mandatory V1 deliverables.
- Neo4j is mandatory V1 infrastructure and graph projection; Docker/Docker Compose is mandatory from Sprint 0.
- Notification Engine is mandatory V1: in-app center, unread/read state, deep links, preferences, live update channel and selected email testing.
- Contingency planning may reduce sophistication within a mandatory feature, but should not silently move that feature to post-V1.