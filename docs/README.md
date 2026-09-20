# ResearchMap documentation

This directory separates the revised, human-approved baseline from concise engineering guides and recorded decisions.

## Authority order

1. Human-approved changes and accepted ADRs
2. Approved V1 baseline documents in `baseline/`
3. Canonical engineering guides in this directory
4. Issues and implementation notes
5. Existing code behavior

Code is evidence of implementation, not authority to redefine the product. See `governance/source-of-truth.md` for conflict handling.

## Map

| Area | Start here | Purpose |
| --- | --- | --- |
| Baseline | [Baseline index](baseline/README.md) | Preserved approved design documents |
| Product | [Product overview](product/product-overview.md) | Purpose, V1 boundary, roles, non-goals |
| Architecture | [System architecture](architecture/system-architecture.md) | Components, ownership, data flows |
| Data | [Domain model](data/domain-model.md), [ResearchWork lifecycle](data/research-work-lifecycle.md), [data ownership](data/data-ownership.md) | Canonical entities, governed lifecycle, authoritative stores and projections |
| Intelligence | [Intelligence guardrails](intelligence/guardrails.md), [AI Gateway](intelligence/ai-gateway.md), [integrity analysis](intelligence/integrity-analysis.md) | Human boundaries, explainability, provider abstraction and evaluation |
| API | [API conventions](api/api-conventions.md) | Contract and error conventions |
| Security | [Threat surface](security/threat-surface.md) | Required controls and reviews |
| Development | [Workflow](development/workflow.md) | Issue-to-merge process and agent handoffs |
| Agent harness | [Harness V1.1](../harness/README.md) | Structured task intake, portable context routing, skills, verification, risk gates and persistent state |
| Testing | [Test strategy](testing/test-strategy.md) | Test layers and critical scenarios |
| Sprints | [Sprint map](sprints/README.md) | Delivery sequence |
| Decisions | [ADR index](adr/README.md) | Accepted architecture decisions |

Concise guides do not replace detailed baseline requirements. They help contributors locate and apply them.
