# ResearchMAP V1 — Consolidated Agent Delivery Roadmap

**Status:** Approved for backlog publication on 2026-09-20  
**Purpose:** Convert the approved V1 baseline into a practical set of agent-executable vertical issues  
**Planning model:** 35 core delivery issues, plus separately approved conditional integrations

## 1. Why this roadmap exists

The baseline implementation backlog contains 56 capability stories, while the detailed coverage review identifies more than one hundred engineering, testing and governance concerns. Creating one GitHub issue for every concern would produce excessive coordination, repeated context loading and fragmented pull requests.

This roadmap therefore separates three levels:

| Level | Purpose | Agent execution |
|---|---|---|
| Milestone | Groups a coherent product capability and exit gate | Not implemented directly |
| Vertical issue | Delivers one demonstrable outcome in one focused pull request | Given to an implementation agent |
| Acceptance checklist | Preserves detailed architecture, security, test and UX coverage | Embedded in the vertical issue |

The detailed concerns are not removed. They become acceptance criteria, tests and review checks inside the 35 vertical issues.

## 2. Execution contract

Before an issue receives the `agent-ready` state, it must define:

- one observable outcome and primary actor;
- entry point, persistence effect and demonstration path;
- affected modules and exclusive write scope;
- authorization, visibility and failure behaviour;
- audit and notification effects;
- explicit dependencies and non-goals;
- behaviour-first acceptance criteria;
- risk and required human gates;
- deterministic verification commands; and
- the baseline sections and ADRs needed by that issue.

Only dependency-ready issues receive committed task contracts. Agents must not load the entire roadmap or all baseline documents for ordinary implementation work.

The normal execution request is:

> Implement issue `RM-XXX` using the ResearchMAP harness. Respect its dependencies and human gates, use TDD, update persistent state and handoff, and open a draft pull request.

## 3. Common Definition of Done

Every implementation issue must:

1. begin with a failing behaviour or contract test;
2. deliver the declared vertical outcome through its real entry point;
3. enforce authorization and visibility in backend application services;
4. cover success, denial, validation and material failure paths;
5. preserve audit, provenance, immutability and evidence separation where applicable;
6. provide relevant loading, empty, error and retry states;
7. include migrations, rollback/retry considerations and deterministic fixtures where applicable;
8. update affected API, setup, architecture or user documentation;
9. pass task-specific checks and `python tools/researchmap.py verify --scope all`; and
10. record exact evidence, limitations and next actions in repository-persistent state and handoff files.

## 4. Dependency shape

```mermaid
flowchart TD
    M0["M0 Repository ready"] --> M1["M1 Foundation and identity"]
    M1 --> M2["M2 Proposals and lifecycle"]
    M2 --> M3["M3 Submissions and ingestion"]
    M3 --> M4["M4 Quality and integrity"]
    M3 --> M5["M5 Knowledge and discovery"]
    M4 --> M6["M6 Institutional value"]
    M5 --> M6
    M6 --> M7["M7 Publication and governance"]
    M1 --> M8["M8 AI and import"]
    M7 --> M9["M9 Hardening and release"]
    M8 --> M9
```

Milestones describe the primary sequence. An issue may be pulled forward only when all of its recorded dependencies and human gates are satisfied.

## 5. Core implementation issues

### M0 — Repository and decision readiness

**Exit gate:** the repository can safely accept agent work, and no unresolved institutional policy blocks the first product slices.

| ID | Vertical outcome | Acceptance summary | Dependencies | Risk | Baseline coverage |
|---|---|---|---|---|---|
| `RM-000` | Repository accepts governed agent work | Harness V1.1 is present on `main`; protected-branch rules require PRs and CI; a controlled issue proves draft-contract creation, invalid feedback and comment update behaviour | None | High | Harness governance and repository workflow |
| `RM-001` | Implementation policies are explicitly approved | Workflow stages, demonstration standard, publication authority/field allowlist, provider egress, retention and pilot-import decisions are recorded without inventing academic policy | None | High | Product specification §9; V1 scope boundaries |

### M1 — Runnable foundation, identity and authorization

**Exit gate:** an authenticated institutional user can open a role-aware workspace through the real Compose stack, while an unauthorized user is safely denied.

| ID | Vertical outcome | Acceptance summary | Dependencies | Risk | Baseline coverage |
|---|---|---|---|---|---|
| `RM-010` | ResearchMAP starts as a visible walking skeleton | One Compose command starts frontend, API, worker, PostgreSQL/pgvector, Neo4j and local storage; the browser displays dependency readiness and actionable failure states | `RM-000` | Medium | `US-001`, `US-005` |
| `RM-011` | Engineering contracts are executable | Validated configuration, migrations, module packages/public contracts, API/UI conventions, locked dependencies and backend/frontend/service CI gates operate on the scaffold | `RM-010` | Medium | `US-005`; technical architecture §§4, 7, 12–13 |
| `RM-012` | Durable asynchronous work is observable | PostgreSQL-backed jobs, transactional outbox, safe local storage, checksums, retry/idempotency, correlation IDs, structured logs and guarded seed/reset commands are demonstrated end to end | `RM-010`, `RM-011` | High | `US-001`, `US-100`; ADR-007 |
| `RM-013` | Institutional users receive only their authorized workspace | Faculties, departments, periods, users, researcher profiles, multiple roles, sign-in, `/me`, resource policy and privileged identity administration work with negative-access tests | `RM-011`, `RM-012` | High | `US-002`–`US-004`; FR-01 |

### M2 — Proposal to governed ResearchWork

**Exit gate:** a researcher drafts and submits a proposal, receives explainable overlap evidence, and an authorized human decision creates a governed ResearchWork.

| ID | Vertical outcome | Acceptance summary | Dependencies | Risk | Baseline coverage |
|---|---|---|---|---|---|
| `RM-020` | Researcher drafts and versions a proposal | Create/list/detail/editor flows persist a proposal and immutable revisions; earlier versions remain readable and out-of-scope users are denied | `RM-013` | Medium | `US-010` |
| `RM-021` | Submitted proposals enter an authorized review queue | Current-version validation, submit transition, event/audit evidence and scoped reviewer queue work; stale or invalid submissions fail safely | `RM-020`, `RM-012` | Medium | `US-011` |
| `RM-022` | Proposal receives explainable overlap evidence | Minimal versioned embeddings and authorized metadata/vector retrieval produce topic, method, technology and context evidence with corpus/model provenance and no automatic decision | `RM-020`, `RM-013`, `RM-012` | High | `US-012`; UC-03 |
| `RM-023` | Human proposal decision creates a ResearchWork | Approve/reject/revise is authorized and audited; approval creates exactly one ResearchWork with type, owner, department and proposal provenance | `RM-021`, `RM-022`, `RM-001` | High | `US-013`, `US-020` |
| `RM-024` | ResearchWork follows an approved workflow | Versioned BSc/Master’s/faculty templates create instances; authorized transitions append actor, decision, comments and time; invalid state/role returns denial | `RM-023`, `RM-001` | High | `US-021`, `US-022` |
| `RM-025` | Research team and governance users see actionable lifecycle views | Participant contributions, supervisor/reviewer/examiner assignment history, workflow timeline and role-aware dashboards expose only authorized records behind each count | `RM-024`, `RM-013` | High | `US-023`, `US-024` |

### M3 — Outputs, immutable submissions and ingestion

**Exit gate:** a researcher uploads a governed immutable version; the worker extracts content and presents metadata candidates for human validation.

| ID | Vertical outcome | Acceptance summary | Dependencies | Risk | Baseline coverage |
|---|---|---|---|---|---|
| `RM-030` | Researcher manages outputs and governed submission requirements | Typed outputs and workflow-linked submissions can be created/listed/viewed with correct ownership and organizational scope | `RM-024`, `RM-025` | Medium | `US-030`, `US-031` |
| `RM-031` | Researcher uploads an immutable SubmissionVersion | Streaming validation, safe storage key, size/type policy, checksum, monotonic version and original-file authorization work atomically; correction creates a new version | `RM-030`, `RM-012` | High | `US-032`, `US-033`; UC-08 |
| `RM-032` | Uploaded version is processed into traceable text and chunks | Worker extracts PDF/DOCX text, sections, references and chunks with page/span, hash and processor provenance; queued/partial/failed/retry states are visible | `RM-031`, `RM-012` | High | `US-040`, `US-041` |
| `RM-033` | Authorized user validates extracted metadata | Candidates show source evidence/confidence; accept/reject/correct records validator and time; no candidate silently becomes authoritative | `RM-032`, `RM-013` | High | `US-042`, `US-043` |

### M4 — Standards, review and integrity evidence

**Exit gate:** deterministic compliance and internal similarity evidence support, but never replace, an authorized academic decision against one exact version.

| ID | Vertical outcome | Acceptance summary | Dependencies | Risk | Baseline coverage |
|---|---|---|---|---|---|
| `RM-040` | Faculty manages versioned standards and receives compliance reports | Draft/version/validate/activate flows preserve effective dates; representative deterministic rules generate explainable findings against an exact version | `RM-032`, `RM-001`, `RM-013` | High | `US-050`, `US-051` |
| `RM-041` | Reviewer decides using separate evidence panels | Exact file, compliance, similarity availability and optional AI evidence remain visibly separate; approve/correct/escalate records rationale, audit, transition and notification event | `RM-025`, `RM-031`, `RM-040` | High | `US-052`, `US-053`; UC-10–12 |
| `RM-042` | Internal similarity is explainable and human-controlled | Authorized corpus version, chunk matches, source spans, same-version/template exclusions, rerun history and report UI work without a combined cheating score or misconduct decision | `RM-032`, `RM-022`, `RM-041` | High | `US-060`, `US-061`, core of `US-063` |

### M5 — Authorized semantic and graph discovery

**Exit gate:** authorized users search research and explore rebuildable lineage without restricted records leaking through results, snippets, counts or graph nodes.

| ID | Vertical outcome | Acceptance summary | Dependencies | Risk | Baseline coverage |
|---|---|---|---|---|---|
| `RM-050` | User performs authorized hybrid research search | Versioned pgvector metadata/abstract/chunk indexes, filters, metadata/vector ranking, explanations, pagination and visibility-before-ranking rules work with stale-index handling | `RM-022`, `RM-033`, `RM-013` | High | `US-070`, `US-071` |
| `RM-051` | Verified institutional relationships appear in Neo4j | Stable PostgreSQL identifiers project idempotently; failures expose lag; reconciliation and full rebuild reproduce the verified graph | `RM-023`, `RM-030`, `RM-033`, `RM-012` | High | `US-072`; ADR-004 |
| `RM-052` | User explores related work and lineage safely | Related-work, lineage and area-centred graph APIs/UI explain relationships and pass cross-department, visibility, snippet, count, file and graph leakage tests | `RM-050`, `RM-051` | High | `US-073`; UC-14–15 |

### M6 — Institutional value and research engagement

**Exit gate:** governance users can inspect evidence-backed coverage, researchers can request collaboration, and software outputs can receive resilient GitHub enrichment.

| ID | Vertical outcome | Acceptance summary | Dependencies | Risk | Baseline coverage |
|---|---|---|---|---|---|
| `RM-060` | Governance user explores reconciled research coverage | Filters, counts, trends, sparse-value privacy and drill-down reconcile with authorized PostgreSQL records and avoid automatic quality/gap claims | `RM-025`, `RM-033`, `RM-050` | High | `US-080` |
| `RM-061` | Recognition and collaboration are governed workflows | Authorized recognition retains evidence/verifier; collaboration/continuation requests support inbox and decision states with notifications but no chat or automatic allocation | `RM-025`, `RM-052`, `RM-012` | High | `US-081`, `US-082` |
| `RM-062` | Software output receives resilient GitHub metadata | Owner links a repository, syncs through an adapter, sees cached metadata/status during outage or rate limit, and never receives an academic quality score from activity | `RM-030`, `RM-012`, `RM-001` | High | `US-110`; UC-19 |

### M7 — Controlled publication, notifications and audit

**Exit gate:** approved output data can reach the public portal only through a governed projection, while institutional events produce safe notifications and searchable audit history.

| ID | Vertical outcome | Acceptance summary | Dependencies | Risk | Baseline coverage |
|---|---|---|---|---|---|
| `RM-070` | Authorized staff govern publication requests | Requester selects metadata/full text/embargo; queue exposes rights and eligibility; approve/reject records rationale and creates an idempotent allowlisted PublicationRecord projection | `RM-030`, `RM-041`, `RM-001` | Critical | `US-090`–`US-092`; UC-23–24 |
| `RM-071` | Public user sees only approved research | Public search/detail/authors/areas/file operate only on PublicationRecords; embargo expiry and withdrawal are audited; internal submissions, reviews and integrity evidence cannot leak | `RM-070`, `RM-013` | Critical | `US-093`, `US-094`; UC-25 |
| `RM-072` | Events reach the right users and remain auditable | Recipient rules, in-app centre, deep links, read state, preferences, retry/deduplication and governance audit search work across core lifecycle events without recipient or payload leakage | `RM-012`, `RM-021`, `RM-041`, `RM-061`, `RM-070` | High | `US-100`–`US-103`; FR-14 |

### M8 — Provider-independent AI and historical import

**Exit gate:** optional intelligence assists authorized users with provenance and safe degradation, and a controlled historical batch can be validated before authoritative commit.

| ID | Vertical outcome | Acceptance summary | Dependencies | Risk | Baseline coverage |
|---|---|---|---|---|---|
| `RM-080` | ResearchMAP has a safe provider-independent AI Gateway | Common schemas, local/disabled mode, provider health isolation, structured validation, model/prompt/policy provenance and local-only/redaction/egress rules operate without authoritative writes | `RM-011`, `RM-012`, `RM-001` | Critical | `US-120`, `US-122`; ADR-006, ADR-009, ADR-013 |
| `RM-081` | Authorized users receive evidence-linked AI assistance | Metadata assistance, summary, classification, related-work explanation and version-change support remain advisory, source-linked and human-validated; disabled/provider-unavailable states preserve core workflows | `RM-080`, `RM-033`, `RM-050` | High | `US-121`; UC-26 |
| `RM-082` | Research administrator imports a validated historical pilot | Manifest/files are staged; metadata, duplicates, people and taxonomies are reconciled; only validated records commit with original IDs/checksums/provenance and post-commit projection status | `RM-013`, `RM-033`, `RM-051`, `RM-001` | Critical | `US-130`; UC-21 |

### M9 — Evaluation, recovery and release readiness

**Exit gate:** the V1 acceptance journeys, security boundaries, recovery processes and measurable intelligence behavior are reproducible and documented.

| ID | Vertical outcome | Acceptance summary | Dependencies | Risk | Baseline coverage |
|---|---|---|---|---|---|
| `RM-090` | Intelligence claims have reproducible evaluation evidence | Versioned authorized/anonymized sets measure extraction, retrieval, overlap, similarity, classification and explanation usefulness with error/latency/resource analysis | `RM-033`, `RM-042`, `RM-050`, `RM-081` | High | `US-131` |
| `RM-091` | Authoritative state can be restored and projections rebuilt | PostgreSQL/document backup and restore succeeds; Neo4j and pgvector rebuild/reconcile without changing authoritative state; recovery evidence is recorded | `RM-051`, `RM-082` | Critical | `US-132` |
| `RM-092` | Security, visibility, accessibility and resilience gates pass | Full role/resource matrix, upload/input/provider/container/dependency review, keyboard/focus/contrast/responsive checks and bounded performance/outage tests pass or receive explicit acceptance | All implemented capability issues | Critical | `US-133`; security threat surface |
| `RM-093` | ResearchMAP V1 is demonstrable and releasable | Automated proposal, correction, discovery/coverage and publication journeys pass; pilot deployment, operator/user guidance, synthetic seed data, limitations and release evidence are complete | `RM-090`–`RM-092`, `RM-071`, `RM-072` | Critical | Product acceptance measures; milestone G6 |

## 6. Conditional add-on issues

These issues are not opened or implemented until the associated decision in `RM-001` explicitly enables them. Their disabled adapter paths and graceful-degradation behaviour remain part of the core issues above.

| ID | Conditional outcome | Activation condition | Depends on |
|---|---|---|---|
| `RM-C01` | External institutional similarity provider | Institution supplies an approved provider and document-egress policy | `RM-042`, `RM-001` |
| `RM-C02` | Experimental AI-authorship risk evidence | Human owner approves a demonstration and limitation wording | `RM-080`, `RM-041`, `RM-001` |
| `RM-C03` | Cloud LLM provider adapter | Cloud processing and credential policy are approved | `RM-080`, `RM-001` |
| `RM-C04` | Crossref scholarly enrichment | External scholarly discovery is approved for the demonstration | `RM-050`, `RM-001` |
| `RM-C05` | ORCID linking | Institutional identity-linking policy is approved | `RM-013`, `RM-001` |
| `RM-C06` | S3-compatible storage provider | Pilot deployment requires non-local object storage | `RM-012`, `RM-001` |
| `RM-C07` | Email notification provider | Institution approves email events and credentials | `RM-072`, `RM-001` |

## 7. Baseline story coverage

| Baseline stories | Consolidated issues |
|---|---|
| `US-001`–`US-005` | `RM-010`–`RM-013` |
| `US-010`–`US-013` | `RM-020`–`RM-023` |
| `US-020`–`US-024` | `RM-023`–`RM-025` |
| `US-030`–`US-033` | `RM-030`, `RM-031` |
| `US-040`–`US-043` | `RM-032`, `RM-033` |
| `US-050`–`US-053` | `RM-040`, `RM-041` |
| `US-060`–`US-063` | `RM-042`, `RM-C01`, `RM-C02` |
| `US-070`–`US-073` | `RM-050`–`RM-052` |
| `US-080`–`US-082` | `RM-060`, `RM-061` |
| `US-090`–`US-094` | `RM-070`, `RM-071` |
| `US-100`–`US-103` | `RM-012`, `RM-072` |
| `US-110`–`US-112` | `RM-062`, `RM-C04`, `RM-C05` |
| `US-120`–`US-122` | `RM-080`, `RM-081` |
| `US-130`–`US-133` | `RM-082`, `RM-090`–`RM-092` |

All 14 functional requirements, mandatory V1 concepts and six baseline connected journeys are covered. The consolidation changes packaging, not approved scope.

## 8. Issue activation policy

1. Register milestones and roadmap issues only after this draft receives human approval.
2. Mark only the next two or three non-overlapping issues as candidates for readiness work.
3. Convert a candidate into the structured GitHub issue form.
4. Let Harness V1.1 generate and validate its draft contract.
5. Resolve every open decision and dependency before applying `agent-ready`.
6. Deliberately commit the approved task contract.
7. Invoke one implementation agent with the issue identifier.
8. Merge only after deterministic checks, demonstration evidence and required human gates pass.

Parallel execution is permitted only when write scopes do not overlap. Milestones are not implementation prompts, and agents must not implement a milestone as one change.

## 9. Backlog publication record

The approved core backlog was published on 2026-09-20 as GitHub issues
[#10](https://github.com/Phineas-bot/ResearchMAP/issues/10) through
[#44](https://github.com/Phineas-bot/ResearchMAP/issues/44). The issue ranges are:

| Milestone | Published issues |
|---|---|
| M0 | `RM-000`–`RM-001` (`#10`–`#11`) |
| M1 | `RM-010`–`RM-013` (`#12`–`#15`) |
| M2 | `RM-020`–`RM-025` (`#16`–`#21`) |
| M3 | `RM-030`–`RM-033` (`#22`–`#25`) |
| M4 | `RM-040`–`RM-042` (`#26`–`#28`) |
| M5 | `RM-050`–`RM-052` (`#29`–`#31`) |
| M6 | `RM-060`–`RM-062` (`#32`–`#34`) |
| M7 | `RM-070`–`RM-072` (`#35`–`#37`) |
| M8 | `RM-080`–`RM-082` (`#38`–`#40`) |
| M9 | `RM-090`–`RM-093` (`#41`–`#44`) |

Every published issue is unassigned and remains backlog-only. No issue carries an
`agent-ready` state, and none of the conditional `RM-C*` add-ons has been opened.
Milestone identity is recorded in each issue title and body; GitHub milestone objects
can be attached later without changing task identity, dependency order or scope.

## 10. Approval record

The human project owner approved this roadmap for backlog publication on 2026-09-20 with the following controls:

- 35 core issues are the accepted execution granularity;
- the seven conditional add-ons remain inactive by default;
- `RM-000` and `RM-001` precede product implementation;
- only two or three issues may be prepared as `agent-ready` at a time; and
- the 56 baseline stories remain the authoritative coverage source while this roadmap governs agent-sized delivery packaging.
