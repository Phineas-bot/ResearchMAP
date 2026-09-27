# ResearchMAP agent instructions

These are the always-on project rules. A nested `AGENTS.md` adds local rules for its subtree. Product baselines and accepted ADRs outrank task text; stop and surface a real conflict instead of guessing.

## Start work

Use the GitHub issue or the user's request as the task source.

Before editing:

1. Confirm the goal and observable acceptance criteria are clear enough to test.
2. Read only the linked specifications, the nearest scoped `AGENTS.md`, and documents needed by the affected boundary.
3. Classify risk using `harness/governance.md`.
4. For low or medium risk, proceed. For high risk, obtain plan approval. For critical execution, obtain explicit authorization.

Use `python tools/harness.py preflight --risk <level>` when a machine-readable gate summary is useful.

## Architecture invariants

- Build a modular monolith. Modules communicate through public interfaces or domain events.
- `ResearchWork` is the canonical aggregate for BSc, Master's, and faculty research.
- PostgreSQL is authoritative. pgvector and Neo4j are rebuildable projections.
- Submitted `SubmissionVersion` records are immutable; corrections create new versions.
- Compliance, similarity, AI-risk evidence, and academic review remain separate.
- AI output is advisory and cannot make academic, authorization, or publication decisions.
- Public data comes only from an approved `PublicationRecord` projection.
- External providers remain replaceable, and core workflows run without paid AI APIs.
- Development services remain reproducible with Docker Compose.

Architecture changes require an ADR proposal and explicit approval before implementation.

## Interface

Workspace screens follow the Ledger UI system in `docs/design/ui-system.md`: its tokens, shared components and design rules. Do not invent visual design. A new component, layout or interaction pattern, a new token, or a departure from a design rule needs an approved design first; the UI system explains how to raise one.

## Delivery discipline

- Keep one issue or user request to one bounded, reviewable outcome.
- Start with the highest-value failing behavior test when practical; do not create tests that merely mirror implementation.
- Preserve authorization, visibility, validation, migration, failure-state, accessibility, audit, and notification behavior where affected.
- Never invent product or academic policy, expose secrets, or perform destructive data operations without explicit approval and a recovery plan.
- Do not commit generated output, virtual environments, local databases, model caches, or credentials.

Before handoff, run task-specific checks and `python tools/harness.py verify --scope all` when the environment permits. Report exactly what passed, failed, or could not run in the PR or final response. A tracked handoff file is optional and should be created only when work must survive a long interruption.

## Stop conditions

Stop for a material blocker: conflicting requirements, an unapproved architecture change, ambiguous authorization or academic policy, required credentials, destructive operations, acceptance criteria that cannot be evaluated, or interface work the UI system does not cover.
