# Source-of-truth policy

## Product truth

The revised approved baseline in `docs/baseline/` defines V1 behavior. The product specification governs scope and acceptance; domain/data and intelligence specifications govern their respective models; the technical architecture governs component boundaries. Focused artifacts such as the ERD, API contract, screen map and delivery backlog refine those workstreams.

## Decision truth

Accepted ADRs may clarify or supersede architecture portions of the baseline. Only a human decision owner may change an ADR status to Accepted, Rejected, or Superseded.

## Implementation truth

Tests and code show what is currently implemented. They do not silently override requirements. A discrepancy is documentation drift, an implementation defect, or an unresolved product decision.

## Conflict procedure

1. Record the conflicting sources and exact sections.
2. Prefer the more specific source only when it does not contradict a higher-authority decision.
3. Stop affected implementation.
4. Open an architecture proposal or `needs-human-decision` issue.
5. Resume after the decision is recorded and linked.

Never resolve ambiguity by weakening authorization, visibility, submission immutability, academic review, publication governance, auditability, provenance or human-validation requirements.
