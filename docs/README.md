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
| Intelligence | [Intelligence guardrails](intelligence/guardrails.md), [AI Gateway](intelligence/ai-gateway.md), [AI assistance](intelligence/ai-assistance.md), [integrity analysis](intelligence/integrity-analysis.md), [proposal overlap](intelligence/proposal-overlap.md) | Human boundaries, explainability, provider abstraction and evaluation |
| API | [API conventions](api/api-conventions.md) | Contract and error conventions |
| Design | [Ledger UI system](design/ui-system.md) | Workspace tokens, components, design rules, reference screens and accessibility |
| Security | [Threat surface](security/threat-surface.md) | Required controls and reviews |
| Development | [Workflow](development/workflow.md), [historical pilot import](development/historical-import.md) | Issue-to-merge process, agent handoffs and the import runbook |
| Operations | [Operator guide](development/operator-guide.md), [demonstration data and journeys](development/demo-data.md), [backup and recovery](development/recovery.md) | Setup, release profile, common failures, safe shutdown, seeding and recovery |
| Agent harness | [Harness guide](../harness/README.md) | Issue-to-implementation flow, portable verification and risk-based gates |
| Testing | [Test strategy](testing/test-strategy.md) | Test layers and critical scenarios |
| Sprints | [Sprint map](sprints/README.md) | Delivery sequence |
| Decisions | [ADR index](adr/README.md) | Accepted architecture decisions |

Concise guides do not replace detailed baseline requirements. They help contributors locate and apply them.
