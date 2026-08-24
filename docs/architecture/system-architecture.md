# System architecture

ResearchMap is a containerized modular monolith with PostgreSQL-centered data ownership and rebuildable intelligence projections.

```mermaid
flowchart LR
  U[Browser] -->|HTTPS| F[React + TypeScript]
  F -->|REST API| B[FastAPI modular monolith]
  B --> P[(PostgreSQL + pgvector)]
  B --> Q[Background jobs]
  Q --> P
  Q --> N[(Neo4j projection)]
  Q --> D[Document storage]
  B --> G[GitHub REST API]
  B --> M[Local embedding model]
```

## Core rules

- FastAPI owns business authorization and application transactions.
- PostgreSQL commits institutional state before projections are attempted.
- Embeddings are versioned by model, preprocessing configuration, source content version, and generation time.
- Neo4j nodes and edges carry stable PostgreSQL identifiers and can be rebuilt from authoritative data.
- Background work is idempotent, observable, retryable, and authorized from persisted event context.
- File storage is abstracted from project metadata and cannot become an executable or public path.
- External integration failures do not corrupt authoritative project records.

Deployment topology and detailed component choices are defined in the technical architecture baseline.
