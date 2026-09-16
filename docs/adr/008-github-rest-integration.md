# ADR-008: GitHub REST integration

- Status: Accepted
- Date: 2026-08-23
- Basis: Approved V1 collaboration architecture

## Decision

Integrate GitHub metadata through a server-side REST adapter attached to `SOFTWARE` ResearchOutputs. The adapter is implemented in V1 but linking is optional per ResearchWork. Persist only required attributed metadata and token references under least privilege; never expose credentials to the client.

## Consequences

The adapter must handle private visibility, rate limits, stale data, revoked credentials, timeouts and unavailable repositories without corrupting ResearchWork/output records. Repository activity is not an academic-quality signal.
