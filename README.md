# ResearchMAP

ResearchMAP is an institutional research lifecycle, quality-assurance, discovery and controlled-publication platform. It supports BSc projects, Master's theses, faculty research and their governed outputs from proposal through supervision, versioned submission, review, archive and optional public publication.

This repository contains the revised V1 design baseline and the engineering governance required for agent-assisted development. Specifications describe intended behaviour; they do not prove that a feature is implemented.

## Start here

- [Documentation map](docs/README.md)
- [Source-of-truth policy](docs/governance/source-of-truth.md)
- [Revised V1 scope](docs/product/v1-scope.md)
- [System architecture](docs/architecture/system-architecture.md)
- [Agent Harness V1.1](harness/README.md)
- [Development workflow](docs/development/workflow.md)
- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)

## Architectural identity

```mermaid
flowchart TB
    L[Research lifecycle] --> K[Institutional research knowledge]
    Q[Quality and integrity] --> K
    K --> D[Discovery and analytics]
    K --> P[Controlled publication]
```

The canonical domain record is `ResearchWork`. PostgreSQL owns authoritative state; pgvector and Neo4j are rebuildable projections. Compliance, similarity and AI evidence support human academic review but cannot make institutional decisions.

## Locked architecture

- FastAPI modular monolith with explicit domain modules.
- React and TypeScript institutional application and public portal.
- PostgreSQL as the authoritative datastore.
- pgvector for versioned semantic retrieval.
- Neo4j as a mandatory, rebuildable knowledge-graph projection.
- Immutable `SubmissionVersion` records for governed documents.
- Provider-independent AI and integration gateways.
- Approved `PublicationRecord` projection as the only public-data boundary.
- Local/open-source core intelligence; paid providers are optional.
- Docker Compose as the reproducible local service environment.

## Repository layout

```text
.agents/             Canonical agent roles, skills and task templates
.claude/             Thin Claude Code skill adapters
.github/             Issue, pull-request, dependency and CI policy
backend/             FastAPI application introduced through delivery increments
frontend/            React application introduced through delivery increments
harness/             Portable task, context, risk and state contracts
infrastructure/      Local and deployment infrastructure
docs/baseline/       Revised approved V1 design documents
docs/                Canonical indexes, decisions and engineering guides
tools/               Cross-platform harness and verification entry point
scripts/             Compatibility and development utilities
```

## Current phase

The repository includes Agent Harness V1.1 with structured issue intake, draft task generation, progressive context routing, reusable skills, deterministic verification, persistent state and initial backend import-boundary checks. Product implementation proceeds as test-driven vertical slices; functionality is complete only with executable code and its required tests.
