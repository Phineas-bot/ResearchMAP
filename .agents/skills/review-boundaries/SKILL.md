---
name: review-boundaries
description: Review a ResearchMAP change for specification fit, modular boundaries, authorization, immutable records, projection ownership, AI limits, public visibility, tests, and operational risk.
---

# Review ResearchMAP boundaries

Use for independent review and for high-risk or cross-module changes.

1. Review the diff against the task contract, loaded source references, accepted ADRs, and `harness/governance.md`.
2. Trace inputs through authorization, authoritative storage, projections, outputs, audit and failure paths.
3. Check that PostgreSQL remains authoritative; Neo4j and pgvector remain rebuildable projections; submitted versions remain immutable; public data originates only from approved publication records; and AI/similarity evidence never becomes an academic decision.
4. Check module ownership, API compatibility, migration safety, provider failure behaviour, untrusted-input handling, secrets, logging and rollback.
5. Confirm tests prove the acceptance criteria and sensitive negative paths rather than merely matching implementation details.
6. Report only actionable findings with severity, location, failure scenario, evidence, and required correction. Separate existing issues from regressions introduced by the change.

Recommend approval only when no Blocker or Major finding remains and deterministic checks are green.
