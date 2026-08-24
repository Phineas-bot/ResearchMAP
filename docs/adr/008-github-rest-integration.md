# ADR-008: GitHub REST integration

- Status: Accepted
- Date: 2026-08-23
- Basis: Approved V1 collaboration architecture

## Decision

Integrate GitHub metadata through a server-side REST adapter. Persist only required metadata and token references under least privilege; never expose credentials to the client.

## Consequences

The adapter must handle private visibility, rate limits, stale data, revoked credentials, timeouts, and unavailable repositories without corrupting project records.
