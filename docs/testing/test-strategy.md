# Test strategy

## Layers

- Unit tests for domain rules, validation, policy decisions, scoring helpers, and event construction.
- Repository/integration tests against PostgreSQL and pgvector for queries, migrations, constraints, and transaction behavior.
- Adapter tests for document storage/parsing, Neo4j projection, local models, and GitHub integration.
- API contract tests for schemas, errors, pagination, authorization, and idempotency.
- Frontend component tests for forms, loading, error, empty, success, and accessibility states.
- End-to-end tests for a small set of critical role-based workflows.

## Mandatory scenarios

Authorization and visibility, cross-department access, malformed/oversized uploads, duplicate retries, projection lag/failure, model unavailability, stale embeddings, notification recipient leakage, import rollback, empty historical data, and every fixed regression.

Tests must be deterministic. Mock external networks at unit/contract layers; use controlled local services for integration tests. Record skipped checks in the handoff and never report unrun tests as passing.
