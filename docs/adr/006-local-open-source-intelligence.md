# ADR-006: Local open-source intelligence

- Status: Accepted
- Date: 2026-08-23
- Basis: Approved V1 feasibility and intelligence design

## Decision

Use replaceable, locally runnable open-source models for required semantic, extraction and internal-similarity capabilities. Optional cloud LLMs pass through the AI Gateway; paid hosted APIs are not a core dependency.

## Consequences

The project remains reproducible and affordable. Model downloads, CPU performance, cache management, licensing, evaluation, and graceful unavailability must be designed explicitly.
