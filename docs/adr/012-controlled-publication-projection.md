# ADR-012: Controlled publication projection

- Status: Accepted
- Date: 2026-09-16
- Basis: Revised approved V1 publication architecture

## Decision

Completion or internal visibility does not make research public. Authorized publication approval creates a `PublicationRecord` containing the approved metadata snapshot, full-text permission and optional embargo. Public services read this projection only.

## Consequences

Internal submissions, reviews, integrity evidence and private participant data cannot be reached through public queries. Embargo expiry, withdrawal and metadata changes are audited transitions.
