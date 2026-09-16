# ADR-005: Docker Compose development environment

- Status: Accepted
- Date: 2026-08-23
- Basis: Approved V1 deployment architecture

## Decision

Use Docker Compose as the reproducible local contract for PostgreSQL/pgvector, Neo4j, and eventually application services. Include health checks and environment-based configuration.

## Consequences

Contributors share service versions and startup behavior. Docker is a development prerequisite for full integration checks; unit work must remain practical without starting every service.
