# ResearchMAP — System Use-Case Model

**Scope:** Revised V1 architecture baseline

## 1. Purpose and scope

This document defines actor responsibilities, authorization boundaries and the major interactions supported by ResearchMAP. A role grants capabilities; actual access also depends on department/faculty scope, assignment, visibility and workflow state.

## 2. Actor catalogue

| Actor | Description |
|---|---|
| Researcher | BSc, Master's or faculty researcher participating in ResearchWorks |
| Supervisor | Guides and reviews assigned research |
| Reviewer / Examiner | Evaluates authorized submissions and evidence *(Superseded by RM-100: the Supervisor role now examines; see [V1 implementation policies §1.4](../product/v1-implementation-policies.md#14-supervisors-also-examine).)* |
| Department Coordinator | Reviews proposals, assigns staff and oversees department workflows |
| Faculty Administrator / Dean | Manages standards, escalations, final approval and publication governance |
| Research Administrator | Imports historical work, validates metadata and curates research knowledge |
| System Administrator | Manages users, roles, configuration and providers |
| Public User | Searches approved public research only |
| Background Worker | Executes trusted asynchronous processing under system policy |

## 3. Authorization matrix

Legend: **O** own/participating records, **A** assigned records, **S** authorized organizational scope, **P** public projection.

| Capability | Researcher | Supervisor | Reviewer | Coordinator | Faculty Admin | Research Admin | System Admin | Public |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Create proposal | O | O | O | — | — | — | — | — |
| Review proposal | — | A | A | S | S | — | — | — |
| View ResearchWork | O | A | A | S | S | S | Config | P |
| Upload submission | O | — | — | — | — | Import | — | — |
| Review submission | — | A | A | S | S | — | — | — |
| Manage workflows/standards | — | — | — | Limited | S | — | Config | — |
| Approve publication | — | — | — | Policy | S | Policy | — | — |
| Curate metadata/taxonomies | Own candidate | — | — | S | S | S | Config | — |
| Browse public portal | Yes | Yes | Yes | Yes | Yes | Yes | Yes | P |

## 4. System use-case view

```mermaid
flowchart TB
    R[Researcher] --> P1[Propose and manage research]
    R --> S1[Upload versioned submissions]
    SUP[Supervisor or reviewer] --> RV[Review evidence and decide]
    C[Coordinator or faculty] --> G[Govern workflows, standards and publication]
    A[Research administrator] --> K[Curate institutional research knowledge]
    U[Authorized user] --> D[Discover, explore and collaborate]
    PUB[Public user] --> PP[Browse approved publications]
    W[Background worker] --> X[Extract, check, index and notify]
```

## 5. Use-case catalogue

| ID | Use case | Primary actor | V1 |
|---|---|---|---:|
| UC-01 | Sign in and access role-aware workspace | Institutional user | Yes |
| UC-02 | Create and revise proposal | Researcher | Yes |
| UC-03 | Run/view proposal overlap analysis | Researcher, reviewer | Yes |
| UC-04 | Review proposal | Supervisor/coordinator | Yes |
| UC-05 | Create ResearchWork from approval | Coordinator/system | Yes |
| UC-06 | Assign supervisor/reviewer | Coordinator | Yes |
| UC-07 | Execute workflow transition | Authorized role | Yes |
| UC-08 | Create submission and upload version | Researcher | Yes |
| UC-09 | Process submission version | Background worker | Yes |
| UC-10 | Review compliance/similarity evidence | Supervisor/reviewer | Yes |
| UC-11 | Request corrections | Supervisor/reviewer | Yes |
| UC-12 | Approve final submission | Authorized reviewer | Yes |
| UC-13 | Manage research outputs | Researcher/admin | Yes |
| UC-14 | Search authorized research | Institutional user | Yes |
| UC-15 | Explore knowledge graph and lineage | Institutional user | Yes |
| UC-16 | Explore research coverage | Governance user | Yes |
| UC-17 | Request/respond to collaboration | Researcher/owner | Yes |
| UC-18 | Grant research recognition | Authorized staff | Yes |
| UC-19 | Link/synchronize GitHub repository | ResearchWork owner acting as researcher | Yes |
| UC-20 | Receive workflow notification | Institutional user | Yes |
| UC-21 | Import and validate historical research | Research admin | Yes |
| UC-22 | Configure standards | Faculty/system admin | Yes |
| UC-23 | Request publication | Researcher/authorized staff | Yes |
| UC-24 | Approve/reject publication | Authorized faculty staff | Yes |
| UC-25 | Browse public research | Public user | Yes |
| UC-26 | Use AI-assisted summary/explanation | Authorized user | Configurable |

## 6. Critical use cases

### UC-03 — Proposal overlap analysis

**Preconditions**

- The proposal has sufficient title/abstract content.
- The actor may view the proposal.
- Candidate comparison works pass authorization rules.

**Main flow**

1. Researcher requests analysis or submits a proposal.
2. System normalizes the current proposal version.
3. System retrieves related authorized ResearchWorks using metadata and vectors.
4. System groups overlap evidence by topic, method, technology and context.
5. System stores model/corpus versions and matched evidence.
6. Researcher and reviewer receive an explainable report.

**Acceptance condition:** the report supports review but contains no automatic proposal decision.

### UC-08/09 — Upload and process a submission version

**Preconditions**

- Actor participates in the ResearchWork.
- Workflow permits the submission.
- File meets configured type and size rules.

**Main flow**

1. Researcher selects the Submission and uploads a file.
2. System validates the file, computes a checksum and stores the original.
3. System creates an immutable SubmissionVersion.
4. Worker extracts text/metadata and runs independent compliance, embedding and similarity jobs.
5. Optional AI analysis runs only under policy.
6. Reports reference the exact version.
7. Assigned reviewers are notified.

**Alternative flows:** invalid files are rejected before version creation; optional-provider failure is recorded and retried without deleting the version.

**Acceptance condition:** the original file and version identity cannot be silently changed.

### UC-10/11/12 — Review submission evidence

**Preconditions**

- Reviewer is assigned or authorized by organizational scope.
- Reports are ready or explicitly marked unavailable.

**Main flow**

1. Reviewer opens the exact submission version.
2. System presents compliance, similarity and optional AI evidence separately.
3. Reviewer examines matched sources and findings.
4. Reviewer records feedback and chooses approve, correct or escalate.
5. System validates the transition, writes review/history and emits events.
6. Researcher receives a notification.

**Acceptance condition:** only the authorized human decision changes academic workflow state.

### UC-14/15 — Authorized discovery and lineage

**Preconditions:** user is authenticated for internal discovery; public users use the public portal.

**Main flow**

1. User enters a query and optional filters.
2. System builds an authorization scope.
3. Metadata, vector and graph retrieval run within that scope.
4. System ranks results and explains matching evidence.
5. User opens a permitted detail or lineage view.

**Acceptance condition:** restricted works never leak through counts, snippets, graph nodes or files.

### UC-23/24/25 — Controlled publication

**Preconditions**

- ResearchWork is eligible under policy.
- A ResearchOutput is selected.
- Requester and approver are authorized.

**Main flow**

1. Requester selects public metadata, full-text choice and optional embargo.
2. Authorized staff reviews rights, quality and visibility.
3. Approver accepts or rejects with rationale.
4. On approval, system creates a PublicationRecord projection.
5. Public portal exposes only approved fields/files.
6. Embargo expiry or withdrawal is audited.

**Acceptance condition:** no internal submission, review or integrity report is directly exposed.

### UC-21 — Historical import and validation

1. Research administrator uploads an authorized batch and source manifest.
2. System stages files and candidate metadata.
3. Administrator resolves duplicates, people, taxonomies and document purpose.
4. System creates authoritative records only after validation.
5. Graph/vector projections are generated after commit.

**Acceptance condition:** original identifiers and provenance remain traceable.

## 7. Trust and approval boundaries

- Public and institutional access are separate paths.
- Researchers cannot self-approve proposals, final reviews, recognition or publication.
- Similarity and AI evidence cannot make academic decisions.
- Background workers derive evidence but cannot bypass workflow authorization.
- External providers cannot become the source of truth for institutional state.
- System administrators configure the platform but do not automatically gain academic decision authority.

## 8. V1 use-case baseline

V1 is accepted when a demonstration can complete these connected journeys:

1. proposal → overlap evidence → approval → ResearchWork;
2. ResearchWork → assigned workflow/supervisor → submission version;
3. processing → compliance/similarity evidence → human correction/approval;
4. archive → semantic/graph discovery → coverage/lineage;
5. output → publication request → approved public portal; and
6. committed events → in-app notifications and rebuildable projections.
