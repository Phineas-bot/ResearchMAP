# ResearchMAP — UI/UX Screen Map

**Scope:** Revised V1 architecture baseline

## 1. Experience principles

- Show the user's next permitted action first.
- Separate authoritative state from AI/provider suggestions visually.
- Present compliance, similarity and AI-risk evidence as distinct panels.
- Never expose private data through search snippets, graph previews or counts.
- Preserve version and decision context on every review screen.
- Keep governance dashboards evidence-based and drillable.
- Build accessible keyboard, focus, contrast, error and responsive states.

## 2. Three product experiences

```mermaid
flowchart TB
    RM[ResearchMAP] --> R[Researcher Workspace]
    RM --> G[Faculty Governance Workspace]
    RM --> P[Public Research Portal]
```

The same authenticated application can adapt navigation by capability. The public portal uses a separate public data contract.

## 3. Role-aware navigation

### Researcher Workspace

- Dashboard
- My Proposals
- My Research
- Submissions
- Discover Research
- Collaboration
- Notifications
- Profile

### Supervisor / Reviewer Workspace

- Dashboard
- Assigned Research
- Proposal Reviews
- Submission Reviews
- Discover Research
- Notifications

### Governance Workspace

- Faculty Dashboard
- Research Portfolio
- Review Queues
- Standards
- Coverage Explorer
- Publication Requests
- Recognition
- Imports and Curation
- Audit and Configuration, where authorized

### Public Portal

- Public Research
- Research Detail
- Authors
- Research Areas
- Public Search

## 4. Screen inventory

| ID | Screen | Primary users |
|---|---|---|
| S-01 | Sign in | Institutional users |
| S-02 | Role-aware dashboard | All institutional users |
| S-03 | Proposal list | Researcher/reviewer/coordinator |
| S-04 | Proposal editor and versions | Researcher |
| S-05 | Proposal overlap report | Researcher/reviewer |
| S-06 | Proposal review | Supervisor/coordinator |
| S-07 | ResearchWork portfolio | Authorized institutional users |
| S-08 | ResearchWork detail | Participants/assigned/governance |
| S-09 | Workflow timeline | Research team/governance |
| S-10 | Participants and assignments | Coordinator/authorized staff |
| S-11 | Submission workspace | Researcher |
| S-12 | Submission version detail | Researcher/reviewer |
| S-13 | Evidence and academic review | Supervisor/reviewer |
| S-14 | Research outputs | Researcher/admin |
| S-15 | Publication request | Authorized requester |
| S-16 | Publication review queue/detail | Faculty/publication authority |
| S-17 | Research discovery | Authorized institutional users |
| S-18 | Research detail and lineage | Authorized institutional users |
| S-19 | Coverage Explorer | Coordinator/faculty/admin |
| S-20 | Recognition management | Authorized staff |
| S-21 | Collaboration requests | Researchers/owners |
| S-22 | Notification centre | Institutional users |
| S-23 | Standards management | Faculty/system administrator |
| S-24 | Historical import and validation | Research administrator |
| S-25 | Public research search | Public users |
| S-26 | Public research detail | Public users |

## 5. Information architecture

```mermaid
flowchart TB
    D[Dashboard] --> W[ResearchWork]
    W --> WF[Workflow]
    W --> S[Submissions]
    W --> O[Outputs]
    S --> V[Versions]
    V --> E[Evidence and review]
    O --> P[Publication]
    W --> K[Knowledge and lineage]
```

## 6. Core journeys

### 6.1 Proposal to active work

```mermaid
flowchart TB
    A[Proposal editor] --> B[Overlap report]
    B --> C[Submit]
    C --> D[Review screen]
    D -->|Approve| E[ResearchWork dashboard]
    D -->|Revise| A
```

### 6.2 Submission correction cycle

```mermaid
flowchart TB
    A[Upload version] --> B[Processing status]
    B --> C[Reviewer evidence view]
    C -->|Corrections| D[Feedback]
    D --> A
    C -->|Approve| E[Workflow timeline]
```

### 6.3 Publication

```mermaid
flowchart TB
    A[Select output] --> B[Choose metadata, file and embargo]
    B --> C[Publication review]
    C -->|Approve| D[Public preview]
    D --> E[Public detail]
```

## 7. Key screen definitions

### S-02 — Dashboard

**Researcher cards:** active ResearchWorks, next workflow action, submission deadlines, corrections and notifications.

**Supervisor/reviewer cards:** pending proposals, submissions ready for review, overdue decisions and assigned work.

**Faculty cards:** active research by stage, pending approvals, compliance exceptions, similarity reviews, publication requests and coverage summary.

All cards link to the filtered evidence list behind the count.

### S-05 — Proposal overlap report

- proposal version identity;
- analysis/corpus version and completion state;
- related ResearchWorks ranked with access-safe snippets;
- overlap categories: topic, method, technology and context;
- reviewer notes and proposal decision displayed separately;
- explicit warning that similarity does not determine approval.

### S-08 — ResearchWork detail

Header: title, research type, status, department, academic period and visibility.

Tabs:

- Overview
- Workflow
- People
- Submissions
- Outputs
- Related Research
- Collaboration
- Recognition
- Audit, where authorized

### S-12 — Submission version detail

- immutable version number, file checksum, uploader and time;
- safe file preview/download;
- processing status timeline;
- links to compliance, similarity and AI-analysis panels;
- version-to-version change summary when available;
- review/feedback history.

### S-13 — Evidence and academic review

```text
[Version identity and file]
[Compliance findings] [Similarity evidence] [AI assistance]
[Source/evidence drawer]
[Reviewer comments]
[Approve] [Request corrections] [Escalate]
```

Evidence panels use distinct labels and do not produce a single combined integrity badge.

### S-19 — Coverage Explorer

- filters for research type, stage, department, year, area, technology and output;
- counts and trends, not automatic quality claims;
- clickable cells/segments opening the underlying authorized ResearchWorks;
- suppressed or generalized values where small counts could reveal restricted records.

### S-23 — Standards management

- profile scope, version and effective dates;
- deterministic rule list and test preview;
- draft → validation → activation flow;
- clear warning that activating a new version does not rewrite historical reports.

### S-24 — Historical import

- batch manifest and source;
- staged file status;
- candidate metadata with source evidence;
- duplicate/person/taxonomy resolution;
- validation summary before commit;
- projection/index status after commit.

### S-25/S-26 — Public portal

Only approved PublicationRecords appear. The public detail includes approved metadata, authors, abstract, research area and an allowed full-text link. It never displays internal submissions, reviews, integrity evidence, workflow history or private participant details.

## 8. State and feedback patterns

Every asynchronous screen distinguishes:

- not started;
- queued;
- processing;
- completed;
- partially completed;
- failed with retry/support action; and
- provider unavailable.

Empty states explain whether there is no data, no permission, no matching result or an analysis that has not run.

## 9. Accessibility and privacy checks

- All actions and diagrams have keyboard-accessible alternatives.
- Focus remains predictable after dialogs, uploads and validation errors.
- Colour never carries status alone.
- Tables provide labels, headings and responsive alternatives.
- File previews have accessible download fallbacks.
- Unauthorized resources return safe states without confirming their existence.
- Public and internal layouts are visually and technically distinct.

## 10. V1 UI boundary

V1 includes workflow dashboards, evidence-based review, discovery/graph views, Coverage Explorer, collaboration, recognition, notifications and the public portal. Rich text collaboration, real-time chat, complex workflow design and full journal interfaces are excluded.
