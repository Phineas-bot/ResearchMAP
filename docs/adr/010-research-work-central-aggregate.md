# ADR-010: ResearchWork central aggregate

- Status: Accepted
- Date: 2026-09-16
- Basis: Revised approved V1 product and domain baseline

## Decision

Use `ResearchWork` as the canonical aggregate for BSc projects, Master's theses, faculty research and future governed research types. ResearchProposal approval creates or links a ResearchWork; typed outputs, workflows, participants, supervision and submissions reference it.

## Consequences

Student-specific `Project` APIs and tables are not the primary model. A temporary compatibility layer may map legacy BSc project data, but new development uses ResearchWork terminology and authorization rules.
