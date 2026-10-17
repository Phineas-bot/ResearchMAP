# ResearchMAP

ResearchMAP is an institutional research lifecycle, quality-assurance, discovery and controlled-publication platform. It supports BSc projects, Master's theses, faculty research and their governed outputs from proposal through supervision, versioned submission, review, archive and optional public publication.

This repository contains the revised V1 design baseline and the engineering governance required for agent-assisted development. Specifications describe intended behaviour; they do not prove that a feature is implemented.

## Quick start

You need Docker with Compose v2, at least 16 GB of memory for Docker and 40 GB of free disk. The optional demonstration data also needs Python 3.12 or later on your machine (standard library only). Then run:

```bash
cp .env.example .env            # then change the passwords marked local-only
docker compose up -d --build --wait
docker compose exec -T api alembic upgrade head
python -m tests.e2e.seed_institution   # optional demonstration data
```

Open `http://localhost:3000`. The seed prints its accounts, which use the password `researchmap-demo-only` unless you set `RESEARCHMAP_DEMO_PASSWORD`. To start empty instead, create the first administrator as the [operator guide](docs/development/operator-guide.md#set-up-a-clean-installation) describes. That guide also covers the optional providers, backups, common failures and safe shutdown. [Demonstration data and journeys](docs/development/demo-data.md) describes the seed and the automated V1 journeys.

## Start here

- [Documentation map](docs/README.md)
- [Source-of-truth policy](docs/governance/source-of-truth.md)
- [Revised V1 scope](docs/product/v1-scope.md)
- [System architecture](docs/architecture/system-architecture.md)
- [Agent harness](harness/README.md)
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
.agents/             Canonical agent roles, skills and optional checkpoints
.claude/             Thin Claude Code skill adapters
.github/             Issue, pull-request, dependency and CI policy
backend/             FastAPI application introduced through delivery increments
frontend/            React application introduced through delivery increments
harness/             Portable harness configuration, risk policy and boundary rules
infrastructure/      Local and deployment infrastructure
docs/baseline/       Revised approved V1 design documents
docs/                Canonical indexes, decisions and engineering guides
tools/               Cross-platform harness and verification entry point
scripts/             Development utilities
```

## Current phase

The repository harness guides work from an issue or user request through risk preflight, implementation, verification and review. Its portable verifier enforces repository integrity and backend import boundaries.
