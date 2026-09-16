# ADR-007: Domain-event notifications

- Status: Accepted
- Date: 2026-08-23
- Basis: Approved V1 notification architecture

## Decision

Create role-aware in-app notifications from persisted domain events. Notification policy resolves permitted recipients and creates durable delivery/read records.

## Consequences

Business actions remain decoupled from presentation. Event publication and notification creation need idempotency, auditability, recipient visibility tests, and retry handling.
