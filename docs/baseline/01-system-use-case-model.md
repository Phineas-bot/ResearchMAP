**RESEARCHMAP**

**Engineering Artifact 1 of 5**

**System Use-Case Model**

Actors, permissions, workflows, trust boundaries and detailed use cases

Engineering baseline v1.1 (revised V1 scope) \| 23 August 2026

# Contents

| **01** | Purpose and scope             |
|--------|-------------------------------|
| **02** | Actor catalogue               |
| **03** | Authorization matrix          |
| **04** | System use-case diagram       |
| **05** | Use-case catalogue            |
| **06** | Detailed critical use cases   |
| **07** | Trust and approval boundaries |
| **08** | V1 use-case baseline          |

09 Additional mandatory V1 use cases

# 1. Purpose and scope {#purpose-and-scope}

This document converts the ResearchMap product specification into a concrete interaction model. It defines who can perform which actions, the boundaries between user assistance and institutional decision-making, and the use cases that the implementation must support.

| **Design principle:** ResearchMap provides evidence and workflow support. Academic approval, grading, supervision assignment and publication decisions remain human-controlled. |
|----|

# 2. Actor catalogue {#actor-catalogue}

| **Actor** | **Primary goals** | **Notes** |
|----|----|----|
| Student | Discover previous work; submit proposals; understand overlap; maintain own project; request collaboration. | Own-project write access only unless an institutional role grants more. |
| Lecturer / Supervisor | Discover research; review proposals; validate project metadata; inspect evidence for overlap and supervision relevance. | Supervisor is a lecturer acting in a project-specific role, not a separate identity class. |
| Department Coordinator | Approve/route proposals; oversee research portfolio; view department analytics; manage project recognition. | High-trust academic role. |
| Research Administrator | Ingest historical work; correct metadata; manage taxonomy; verify inferred relationships. | Curates institutional research memory. |
| System Administrator | Manage accounts, roles, configuration and operational audit. | Does not automatically gain access to restricted academic content beyond operational need. |
| Guest / Public | Browse only records explicitly classified PUBLIC. | Optional public surface in V1; can be disabled institution-wide. |

# 3. Authorization matrix {#authorization-matrix}

| **Capability** | **Student** | **Lecturer** | **Coord/Admin** | **Guest** |
|----|----|----|----|----|
| Search/browse permitted research | Yes | Yes | Yes | Public only |
| View restricted departmental records | If permitted | If permitted | Yes by role | No |
| Submit project proposal | Yes | Optional on behalf | Yes | No |
| See proposal similarity evidence | Own proposal | Assigned/reviewer | Yes | No |
| Approve project/proposal | No | If delegated | Yes | No |
| Edit institutional project metadata | Own draft fields | Supervised/assigned | Yes | No |
| Validate inferred graph relationships | Suggest | Yes | Yes | No |
| Ingest historical project batch | No | No | Research Admin | No |
| View institutional analytics | Personal/basic | Departmental | Full authorized scope | Public aggregate only |
| Manage users/roles | No | No | System Admin only | No |

# 4. System use-case diagram {#system-use-case-diagram}

![](media/image2.png){width="6.5in" height="4.317141294838145in"}

*Figure 1. Primary ResearchMap actors and system-level use cases.*

# 5. Use-case catalogue {#use-case-catalogue}

| **ID** | **Use case** | **Primary actor(s)** | **Priority** |
|----|----|----|----|
| UC-01 | Authenticate and establish role context | All registered | MUST |
| UC-02 | Search and filter research catalogue | Student, Lecturer, Admin | MUST |
| UC-03 | Perform semantic research discovery | Student, Lecturer, Admin | MUST |
| UC-04 | View project detail, evidence and lineage | Authorized users | MUST |
| UC-05 | Submit / edit project proposal | Student | MUST |
| UC-06 | Run proposal overlap analysis | Student, Lecturer | MUST |
| UC-07 | Review and decide on proposal | Lecturer, Coordinator | MUST |
| UC-08 | Ingest historical project | Research Admin | MUST |
| UC-09 | Validate extracted metadata | Research Admin, Lecturer | MUST |
| UC-10 | Create/verify project relationship | Lecturer, Admin | MUST |
| UC-11 | View research graph and lineage | Authorized users | MUST |
| UC-12 | Find relevant lecturer evidence | Student, Lecturer | MUST |
| UC-13 | Link repository and continuation status | Project owner/admin | MUST |
| UC-14 | Request project collaboration | Student | MUST |
| UC-15 | View research trends and recognition | Lecturer, Coordinator | MUST |
| UC-16 | Manage taxonomy and data quality | Research Admin | MUST |
| UC-17 | Manage users and roles | System Admin | MUST |
| UC-18 | Export audit/history evidence | Coordinator/Admin | COULD |
| **UC-19** | Synchronize GitHub repository metadata | Project owner/Admin/System | MUST |
| **UC-20** | Manage and receive notifications | All authenticated users | MUST |
| **UC-21** | Manage notification preferences | Authenticated user | MUST |
| **UC-22** | Explore research coverage | Lecturer/Coordinator/Research Admin | MUST |
| **UC-23** | Record/view project recognition | Coordinator/Authorized Lecturer/Student view | MUST |

# 6. Detailed critical use cases {#detailed-critical-use-cases}

## UC-03 - Semantic research discovery

**Primary actor:** Student / Lecturer

### Preconditions

- User is authenticated or public browsing is enabled.

- User has access to at least one project visibility scope.

### Main flow

1\. Enter a natural-language query or topic.

2\. System normalizes query and produces a semantic representation.

3\. System retrieves candidate projects using vector similarity and metadata filters.

4\. System re-ranks using hybrid evidence such as title, abstract, research area and keywords.

5\. System returns ranked projects with visible reasons/overlap signals.

6\. User opens a project or refines filters.

### Alternative / exception flows {#alternative-exception-flows}

- No results: offer broader related areas/keywords without fabricating records.

- Restricted result: hide content not permitted to the current actor.

### Acceptance condition

Relevant project discovery is traceable to actual indexed records; response should be usable within about two seconds on the target departmental dataset.

## UC-06 - Proposal overlap analysis

**Primary actor:** Student

### Preconditions

- Student owns a draft proposal with title and abstract.

### Main flow

1\. Student requests overlap analysis.

2\. System embeds proposal text and retrieves related historical projects.

3\. Hybrid similarity score is calculated per candidate.

4\. System categorizes each match (related, strongly related, potential major overlap, near-duplicate candidate).

5\. System displays evidence, previous project details, lineage and available future-work notes.

6\. Student may revise proposal and rerun analysis.

### Alternative / exception flows {#alternative-exception-flows-1}

- Low confidence: mark evidence as uncertain rather than forcing a category.

- Student cannot use the score as automatic approval or rejection.

### Acceptance condition

At least the top related projects, category, score components and evidence must be visible; analysis result is versioned with the proposal revision.

## UC-08/09 - Historical project ingestion and validation

**Primary actor:** Research Administrator

### Preconditions

- Administrator has ingestion permission.

- Source file passes file-type and size validation.

### Main flow

1\. Upload PDF/DOCX/CSV entry.

2\. System stores original file and checksum.

3\. Text/metadata extraction runs as a background job.

4\. Suggested fields and confidence/provenance are shown.

5\. Administrator corrects or confirms title, abstract, authors, supervisor, year, areas and technologies.

6\. System commits authoritative relational record.

7\. Embedding and graph projections are generated from approved data.

### Alternative / exception flows {#alternative-exception-flows-2}

- OCR required: job enters OCR step.

- Potential duplicate: show warning and existing candidate before approval.

- Extraction failure: retain source and allow manual entry.

### Acceptance condition

No automatically extracted field becomes authoritative without explicit validation when confidence or source policy requires review.

## UC-11 - Explore research lineage

**Primary actor:** Student / Lecturer / Admin

### Preconditions

- At least one project has graph relationships or inferred related edges.

### Main flow

1\. Open Graph/Lineage view.

2\. System loads only authorized nodes/edges.

3\. User expands Project, ResearchArea, Technology and Lecturer nodes.

4\. Verified EXTENDS / INSPIRED_BY edges are visually distinguished from inferred RELATED_TO edges.

5\. User navigates from a graph node to the canonical project page.

### Alternative / exception flows {#alternative-exception-flows-3}

- Large graph: constrain by depth/type/time filter.

- Derived graph unavailable: offer project-list fallback and schedule rebuild.

### Acceptance condition

Graph is functional for discovery and lineage traversal, not decorative; all displayed nodes resolve to canonical database records.

## UC-07 - Review proposal

**Primary actor:** Lecturer / Coordinator

### Preconditions

- Reviewer has permission or assignment to the proposal.

### Main flow

1\. Open proposal.

2\. Inspect student text, similarity evidence and related project history.

3\. Add review note and choose action: request revision, approve for next stage, or reject according to institution policy.

4\. Decision, rationale and actor are written to audit history.

### Alternative / exception flows {#alternative-exception-flows-4}

- Reviewer may override similarity concerns with written rationale.

### Acceptance condition

Every institutional decision is attributable to a human actor and timestamp; ResearchMap never auto-approves or auto-rejects.

# 7. Trust and approval boundaries {#trust-and-approval-boundaries}

| **Boundary** | **System may** | **System must not** |
|----|----|----|
| Proposal similarity | Rank related work and explain evidence. | Automatically reject a proposal solely from similarity score. |
| Supervisor relevance | Show topic alignment based on supervision/research history. | Rank lecturer quality or make final assignment. |
| Metadata extraction | Suggest fields with provenance/confidence. | Silently overwrite verified institutional records. |
| Graph inference | Create candidate RELATED_TO edges with confidence. | Represent inferred edges as verified EXTENDS relationships. |
| Project recognition | Store official evaluation/award evidence. | Equate popularity/likes with academic quality. |

# 8. V1 use-case baseline {#v1-use-case-baseline}

| V1 gate: The first defensible release is complete when UC-01 through UC-11 and UC-17 work end-to-end for one department. Lecturer relevance, collaboration, recognition/coverage, GitHub metadata, automatic extraction and notifications are all V1 blockers. |
|----|

- MUST: identity/RBAC, project catalogue, document ingestion, semantic search, proposal overlap, validation workflow, graph/lineage, audit.

- MUST: lecturer relevance, research trends, Research Coverage Explorer, Project Recognition, repository links/GitHub metadata and continuation status.

- MUST: collaboration requests and Notification Engine. COULD/future: public portal, advanced exports and natural-language graph questions.

# 9. Additional Mandatory V1 Use Cases {#additional-mandatory-v1-use-cases}

## UC-20 - Receive workflow notification

### Preconditions

User is authenticated and an eligible domain event occurs.

### Main flow

1\. Business action commits successfully to PostgreSQL.

2\. Notification service resolves recipients and user preferences.

3\. Notification is stored with resource type/id and action URL.

4\. Unread counter updates through the real-time channel when connected.

5\. User opens notification and is deep-linked to the relevant proposal/project/request.

### Acceptance condition

Notification is never created for an event that failed to commit; read state persists across sessions.

## UC-19 - Synchronize GitHub repository metadata

### Preconditions

Project has an approved GitHub repository link and integration is configured.

### Main flow

1\. Owner/admin requests sync or scheduled refresh runs.

2\. System calls GitHub REST API within configured rate limits.

3\. Selected metadata is normalized and cached with fetched_at/sync status.

4\. Project view updates repository panel.

5\. If sync fails, existing cached metadata remains and an integration notification is created.

### Acceptance condition

Core project data remains available even if GitHub is unavailable.

## UC-22/23 - Explore coverage and recognition

### Preconditions

Authorized institutional project data exists.

### Main flow

1\. User selects year/department/research-area filters.

2\. System aggregates authoritative project relationships and recognition evidence.

3\. Coverage visualizations show counts/trends with drill-down.

4\. Recognition view lists evidence-backed records without popularity-based quality scoring.

### Acceptance condition

Every aggregate can be traced to underlying project records and permissions are respected.
