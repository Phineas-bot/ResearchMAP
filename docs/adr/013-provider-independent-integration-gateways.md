# ADR-013: Provider-independent integration gateways

- Status: Accepted
- Date: 2026-09-16
- Basis: Revised approved V1 technical and intelligence architecture

## Decision

External LLM, scholarly, identity, integrity, repository, notification and storage services are accessed through provider interfaces. Required core workflows operate without optional commercial providers, and provider-specific payloads are mapped to attributed domain evidence.

## Consequences

Adapters require timeouts, failure isolation, provenance and safe credential handling. Sensitive documents leave institutional infrastructure only when policy permits. Replacing a provider must not require redesign of the ResearchMAP domain.
