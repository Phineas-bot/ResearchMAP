# ResearchMap agent instructions

These instructions apply to the entire repository. A more deeply nested `AGENTS.md` adds local rules for its subtree; when rules conflict, the more specific instruction wins unless it contradicts an accepted architecture decision or the approved product baseline.

## Mission

Manage BSc, Master's and faculty research as governed institutional knowledge across proposal, supervision, versioned submission, review, archive, discovery, collaboration and controlled publication.

## Read before changing anything

1. `docs/governance/source-of-truth.md`
2. `docs/product/v1-scope.md`
3. The relevant baseline specification in `docs/baseline/`
4. Relevant accepted ADRs in `docs/adr/`
5. The nearest scoped `AGENTS.md`
6. The issue or task acceptance criteria

If these sources conflict, stop and surface the conflict. Do not silently pick a preferred interpretation.

## Non-negotiable architecture

- Build a modular monolith. A module owns its domain model, service logic, persistence interface, API surface, and tests.
- `ResearchWork` is the canonical aggregate for BSc projects, Master's theses and faculty research.
- PostgreSQL is the source of truth for users, ResearchWorks, proposals, workflows, submissions, reviews, publication, permissions, relationships, notifications, and audit data.
- pgvector stores versioned semantic embeddings and supports semantic retrieval.
- Neo4j is an eventually consistent, rebuildable projection. No user-visible write may exist only in Neo4j.
- Domain events may trigger projections and notifications; they do not bypass domain authorization.
- Submitted `SubmissionVersion` records are immutable; corrections create new versions.
- Compliance, similarity, AI-risk evidence and academic review remain separate records.
- AI and similarity outputs are advisory. They cannot reject proposals, approve ResearchWorks, allocate supervisors, determine misconduct, or publish outputs without the required human decision.
- Public access is available only through an approved `PublicationRecord` projection.
- External providers are replaceable adapters and cannot be required for unrelated core workflows.
- The core system must run without a paid AI API.
- Development services must be reproducible with Docker Compose.

Architecture changes require a proposed ADR and explicit human approval before implementation. Agents may draft the ADR; they may not mark it Accepted.

## Change discipline

- Work from one bounded issue with explicit acceptance criteria.
- Do not invent requirements or mark unimplemented work as complete.
- Do not add a dependency until the standard library or current stack has been considered and the dependency is recorded in the relevant manifest.
- Keep secrets out of source, logs, fixtures, screenshots, and examples. Use `.env.example` with non-secret placeholders.
- Treat uploaded documents, extracted text, repository metadata, and external API responses as untrusted input.
- Preserve migrations and backward compatibility where the issue requires them. Never edit a migration already used by another environment; add a new migration.
- Update documentation and ADR indexes when behavior or decisions change.
- Do not perform destructive database operations without explicit human approval and a recovery plan.
- Do not commit generated build output, virtual environments, local databases, model caches, or credentials.

## Required quality

Every implementation change must include tests at the lowest useful level. Authorization, visibility, validation, failure states, and regressions are first-class test cases. Before handoff, run the checks relevant to the changed area and report exactly what ran and what did not.

The Definition of Ready and Definition of Done are in `docs/development/definitions.md`.

## Branches, commits, and handoff

- Branches: `feat/rm-xxx-description`, `fix/rm-xxx-description`, `docs/rm-xxx-description`, `test/rm-xxx-description`, or `refactor/rm-xxx-description`.
- Use conventional commits and include the issue identifier when one exists.
- Parallel agents use isolated branches/worktrees and must have non-overlapping write ownership unless explicitly coordinated.
- Handoffs use `.agents/templates/handoff.md`; disclose changed files, tests, risks, open decisions, and the recommended next action.

## Stop and escalate

Stop before proceeding when requirements conflict, an architecture boundary must change, credentials are needed, a destructive migration is proposed, authorization is ambiguous, academic policy is being inferred, or acceptance criteria cannot be verified.
