# ResearchMAP — Final-Year Project Pitch

**Proposed BSc Computer Science Final-Year Project**
**Revision:** ResearchWork-centred V1 architecture baseline

## 1. Problem and opportunity

Institutional research is often fragmented across personal devices, departmental folders, printed reports and disconnected repositories. This makes it difficult to:

- discover prior work before approving a new topic;
- monitor research progress and submission quality;
- preserve corrected and approved versions reliably;
- identify research trends, lineage and collaboration opportunities; and
- publish selected outputs without exposing internal reviews or sensitive files.

## 2. Proposed solution

ResearchMAP is an institutional platform that manages the governed path from research proposal to approved work, archive, discovery and optional public publication. It serves BSc researchers, Master's researchers, faculty researchers, supervisors, reviewers, coordinators, research administrators and public users.

```mermaid
flowchart TB
    A[Proposal] --> B[Review]
    B --> C[Active ResearchWork]
    C --> D[Versioned submissions]
    D --> E[Quality and academic review]
    E --> F[Institutional archive]
    F --> G[Discovery]
    F --> H[Approved publication]
```

## 3. Core capabilities

- configurable proposal and research workflows;
- supervision, review, corrections and faculty oversight;
- immutable thesis/report submission versions;
- standards-compliance and internal similarity evidence;
- automatic metadata extraction and AI-assisted summarization;
- semantic search with PostgreSQL and pgvector;
- institutional research knowledge graph with Neo4j;
- Research Coverage Explorer and research lineage;
- research recognition and collaboration requests;
- GitHub enrichment for software outputs;
- controlled publication, embargo and public discovery; and
- in-app notifications, audit history and role-aware access.

## 4. What makes ResearchMAP distinctive

ResearchMAP is not only a repository of completed PDFs. It connects three responsibilities:

| Responsibility | Value |
|---|---|
| Research lifecycle | Tracks proposal, supervision, submissions, corrections and approval |
| Research quality and integrity | Produces explainable evidence for human academic review |
| Institutional research knowledge | Makes approved work searchable, connected, reusable and selectively public |

## 5. Technical feasibility

The V1 uses a modular monolith rather than microservices:

- React frontend and public portal;
- FastAPI backend and background worker;
- PostgreSQL as the authoritative database;
- pgvector for semantic indexing;
- Neo4j for graph projection and lineage;
- local or S3-compatible document storage; and
- Docker Compose for local development and demonstration.

Core operation does not depend on paid APIs. GitHub, Crossref, ORCID, cloud LLMs and external integrity services are connected through replaceable adapters.

## 6. Academic safety principle

Similarity is not automatically plagiarism, and AI-authorship risk is not proof of misconduct. ResearchMAP presents evidence; authorized supervisors, reviewers and faculty staff make academic decisions.

## 7. V1 boundary

The project demonstrates an integrated institutional workflow without attempting to become a journal platform, universal plagiarism crawler, automatic grading system or complex workflow engine.

## 8. Expected value

ResearchMAP should help ICT University preserve research as governed institutional knowledge, reduce avoidable topic duplication, strengthen supervision and quality assurance, reveal research coverage and enable approved work to reach future researchers and the public.
