# ADR-002: PostgreSQL is the source of truth

- Status: Accepted
- Date: 2026-08-23
- Basis: Approved V1 data and technical architecture

## Decision

Persist all institutional, workflow, permission, relationship, notification, and audit state in PostgreSQL. Other stores contain derived data and may be rebuilt.

## Consequences

Transactions and recovery have one authority. PostgreSQL identifiers and version information must flow into projections. Features may not require a successful Neo4j write to preserve authoritative state.
