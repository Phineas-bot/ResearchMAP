# Module boundaries

The modular monolith should converge on these bounded areas. Names may be refined through an ADR, but ownership may not be collapsed into a generic service layer.

| Module | Owns |
| --- | --- |
| Identity and access | Users, roles, sessions/tokens, authorization policy |
| Organization | Faculties, departments, academic periods and institutional reference data |
| Research lifecycle | Proposals, ResearchWorks, participants, supervision and workflow state |
| Documents and submissions | ResearchOutputs, Submissions, immutable versions, validation, extraction state and storage references |
| Review and supervision | Assignments, feedback, corrections and authorized academic decisions |
| Quality and integrity | Standards, compliance findings, similarity reports and separate AI-risk evidence |
| Research knowledge | Taxonomies, hybrid discovery, graph projection, lineage and coverage |
| Publication | Publication requests, decisions, embargoes and public projection |
| Collaboration and recognition | Repository links, continuation, requests and verified achievement |
| Notifications | Domain-event subscriptions, recipients, delivery/read state |
| Governance and audit | Authorization policy, provenance, security and workflow audit events |
| Integration layer | GitHub, Crossref, ORCID, LLM, integrity, email and storage adapters |
| Historical import | Staged batches, records, files, reconciliation and approval evidence; creates authoritative records only through the owning modules' public interfaces (RM-082, ADR-014) |

Modules communicate through explicit service interfaces or domain events. They may not directly mutate another module's persistence objects.

## Assignment ownership

This clarifies the table above; it is not an ADR change (approved on issue #21).

- **Research lifecycle** owns ResearchWork-level participants, supervisors and examiners: who takes part in a work and who is responsible for its supervisor and examiner stages.
- **Review and supervision** owns assignments to review a specific submission or version.

## Application orchestration

This clarifies the rule above; it is not an ADR change (approved on issue #23).

When one use case must change two modules atomically and neither may depend on the other, an application-level orchestrator coordinates them. It lives outside the domain modules (`backend/app/submission_flow` is the first), owns no tables and no rules of its own, and uses only the modules' `public`, `contracts` and `events` surfaces. The module that needs something from the other declares it as a contract, which the orchestrator supplies.

- **Submitting a deliverable:** `research_lifecycle` declares a `SubmissionEvidence` binder in its `contracts`. It performs a submission transition only when given one, and calls it in the same transaction after recording the step. The orchestrator supplies a binder from `documents_submissions.public` that binds the exact clean version, so the step and the binding commit or roll back together. The generic transition endpoint supplies none, so it cannot bypass the evidence requirement.

## Executable import boundary

The initial architecture fitness rule is configured in `harness/import-boundaries.toml` and runs through repository verification. Python code inside one backend domain module may import another module only through its `contracts`, `events`, or `public` package. Direct cross-module imports of domain, application, persistence, infrastructure, route or other internals fail verification. Static import enforcement begins before the application scaffold so each new module enters with the same boundary.
