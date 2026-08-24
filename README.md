# ResearchMap

ResearchMap is an intelligent university research knowledge and collaboration platform. It turns student projects into durable institutional knowledge that later cohorts can discover, compare, extend, and reuse.

This repository currently contains the approved V1 design baseline and the engineering governance needed for agent-assisted development. Product implementation begins in Sprint 0; the presence of a specification does not imply that its feature has been implemented.

## Start here

- [Documentation map](docs/README.md)
- [Source-of-truth policy](docs/governance/source-of-truth.md)
- [V1 scope](docs/product/v1-scope.md)
- [System architecture](docs/architecture/system-architecture.md)
- [Development workflow](docs/development/workflow.md)
- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)

## Locked architecture

- FastAPI modular monolith with explicit domain modules.
- React and TypeScript web client.
- PostgreSQL is the authoritative datastore.
- pgvector is the semantic retrieval index beside institutional data.
- Neo4j is a rebuildable graph projection, never a second source of truth.
- Local/open-source intelligence is the default; paid AI services are not required.
- AI output is advisory and explainable. Humans approve academic decisions.
- Docker Compose provides the reproducible local service environment.

## Repository layout

```text
.agents/             Agent role contracts and task templates
.github/             Issue, pull-request, dependency, and CI policy
backend/             FastAPI application (introduced through Sprint 0)
frontend/            React application (introduced through Sprint 0)
infrastructure/      Local and deployment infrastructure
docs/baseline/       Preserved approved V1 design documents
docs/                Canonical indexes, decisions, and engineering guides
scripts/             Repository validation and development utilities
```

## Current phase

The repository is in engineering-foundation setup. Do not claim product functionality until executable code and its required tests are merged.
