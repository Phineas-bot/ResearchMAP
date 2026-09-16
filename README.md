# ResearchMAP

ResearchMAP is an institutional research lifecycle, quality-assurance, discovery and publication platform. It supports BSc projects, Master's theses, faculty research and their governed outputs from proposal through supervision, versioned submission, review, archive and controlled public publication.

> **Repository status:** architecture and planning baseline for V1. The documents describe the intended system; they are not evidence that every capability is already implemented.

## Architectural identity

```mermaid
flowchart TB
    L[Research lifecycle] --> K[Institutional research knowledge]
    Q[Quality and integrity] --> K
    K --> D[Discovery and analytics]
    K --> P[Controlled publication]
```

ResearchMAP is built around `ResearchWork`, the canonical record for a governed research activity. PostgreSQL is authoritative; pgvector and Neo4j are rebuildable semantic and graph projections. AI and external services provide evidence and assistance, while authorized people make academic decisions.

## V1 capabilities

- Research proposals and configurable workflows
- BSc, Master's and faculty research records
- Supervision, review and faculty oversight
- Immutable, versioned report and thesis submissions
- Standards-compliance checks and internal similarity analysis
- Semantic search, metadata extraction and a Neo4j knowledge graph
- Research Coverage Explorer, recognition and collaboration requests
- Research outputs, publication approval, embargo and a public portal
- Provider-independent AI assistance with provenance
- In-app notifications, audit history and resource-level authorization
- GitHub metadata integration for software outputs
- Docker Compose development and demonstration environment

## Architecture at a glance

```mermaid
flowchart TB
    UI[React institutional UI and public portal] --> API[FastAPI modular monolith]
    API --> W[Background worker]
    API --> PG[(PostgreSQL and pgvector)]
    API --> N[(Neo4j projection)]
    API --> S[(Document storage)]
    API --> I[Integration layer]
    W --> PG
    W --> N
    W --> S
    I --> E[GitHub, Crossref, ORCID, LLM and optional integrity providers]
```

## Documentation map

| Document | Purpose |
|---|---|
| [Product and Requirements Specification](A_Product_and_Requirements_Specification_Revised_V1.md) | Product scope, actors, requirements and V1 boundaries |
| [Domain and Data Design](B_Domain_and_Data_Design_Revised_V1.md) | Domain language, aggregates, lifecycle and data rules |
| [Intelligence Design](C_Intelligence_Design_Revised_V1.md) | Search, similarity, extraction, AI and evaluation design |
| [Technical Architecture](D_Technical_Architecture_Revised_V1.md) | Runtime components, modules, storage and deployment |
| [System Use-Case Model](01_System_Use_Case_Model_Revised_V1.md) | Actors, permissions and critical user interactions |
| [ERD and Database Schema](02_ERD_and_Database_Schema_Revised_V1.md) | Logical relational schema, constraints and projections |
| [REST API Contract](03_REST_API_Contract_Revised_V1.md) | Resource-oriented V1 HTTP contract |
| [UI/UX Screen Map](04_UI_UX_Screen_Map_Revised_V1.md) | Researcher, governance and public experiences |
| [Implementation Backlog](05_Implementation_Backlog_and_Sprint_Plan_Revised_V1.md) | Dependency-ordered delivery plan and acceptance gates |
| [Final-Year Project Pitch](ResearchMap_Final_Year_Project_Pitch_Revised_V1.md) | Concise academic and stakeholder summary |

## Non-negotiable design rules

1. PostgreSQL is the source of truth.
2. Submitted document versions are immutable.
3. Authorization is enforced before search, graph traversal and file access.
4. Compliance, similarity, AI-risk evidence and human decisions remain separate.
5. AI-derived data records its provider, model, policy version and source evidence.
6. Only approved `PublicationRecord` projections are exposed publicly.
7. External providers are replaceable adapters and cannot be critical to basic platform operation.

## Explicitly outside V1

Full journal management, DOI registration, universal web plagiarism crawling, automatic grading or misconduct decisions, real-time collaborative editing, complex BPM tooling, microservices and event-streaming infrastructure are outside the V1 boundary.
