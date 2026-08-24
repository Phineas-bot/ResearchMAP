# ADR-001: FastAPI modular monolith

- Status: Accepted
- Date: 2026-08-23
- Basis: Approved V1 technical architecture

## Context

The BSc scope needs strong domain boundaries without the deployment and distributed-transaction cost of microservices.

## Decision

Implement one FastAPI deployable organized into explicit domain modules. Each module owns its service logic, persistence interface, API surface, and tests. Cross-module work uses application interfaces or domain events.

## Consequences

Local development and transactions remain simple. Boundaries must be enforced by conventions and tests. Extraction to a separate service requires a new ADR when operational evidence justifies it.
