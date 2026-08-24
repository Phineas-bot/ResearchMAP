# ADR-004: Neo4j graph projection

- Status: Accepted
- Date: 2026-08-23
- Basis: Approved V1 graph and technical architecture

## Decision

Use Neo4j Community Edition for research-lineage and graph exploration as an eventually consistent projection of PostgreSQL state.

## Consequences

Graph traversal is expressive and visually compelling. Projection writes must be idempotent and retryable, visibility must be enforced, drift must be observable, and a complete rebuild must be supported.
