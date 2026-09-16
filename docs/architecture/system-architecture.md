# System architecture

ResearchMAP is a containerized modular monolith with PostgreSQL-centred data ownership, a background worker, document storage, rebuildable intelligence projections and provider-independent integrations.

```mermaid
flowchart TB
  U[Institutional UI and public portal] --> B[FastAPI modular monolith]
  B --> P[(PostgreSQL and pgvector)]
  B --> Q[Background worker]
  B --> D[Document storage]
  B --> I[Integration layer and AI Gateway]
  Q --> P
  Q --> N[(Neo4j projection)]
  Q --> D
  Q --> I
```

## Core rules

- FastAPI owns business authorization and application transactions.
- PostgreSQL commits institutional state before projections are attempted.
- Embeddings are versioned by model, preprocessing configuration, source content version, and generation time.
- Neo4j nodes and edges carry stable PostgreSQL identifiers and can be rebuilt from authoritative data.
- Background work is idempotent, observable, retryable, and authorized from persisted event context.
- File storage is abstracted from SubmissionVersion metadata and cannot become an executable or public path.
- Only approved PublicationRecord projections can feed public responses.
- External integration failures do not corrupt authoritative ResearchWork or review state.
- AI provider, model and policy provenance is retained; AI cannot write authoritative academic decisions.

Deployment topology and detailed component choices are defined in the technical architecture baseline.
