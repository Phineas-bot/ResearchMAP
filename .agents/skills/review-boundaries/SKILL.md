---
name: review-boundaries
description: Review a ResearchMAP change for specification fit, module ownership, authorization, data authority, public visibility, AI limits, tests, and operational risk.
---

# Review ResearchMAP boundaries

1. Review the diff against the issue, relevant specifications, accepted ADRs, and `harness/governance.md`.
2. Trace inputs through authorization, authoritative storage, projections, outputs, audit, and failure paths.
3. Confirm PostgreSQL remains authoritative; Neo4j and pgvector remain rebuildable; submitted versions remain immutable; public data uses approved publication records; AI evidence never becomes an academic decision.
4. Check module ownership, API compatibility, migration safety, provider failures, untrusted input, secrets, logging, and rollback.
5. Confirm tests prove the acceptance criteria and sensitive negative paths.
6. Report actionable findings with severity, location, scenario, evidence, and correction.

Recommend approval only when no Blocker or Major finding remains and applicable checks are green.
