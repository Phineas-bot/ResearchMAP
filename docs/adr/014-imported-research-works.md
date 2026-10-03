# ADR-014: Imported ResearchWorks without a proposal

- Status: Accepted
- Date: 2026-10-03
- Owners: ResearchMAP project owner
- Related issue: RM-082 (#40)

## Context

ADR-010 makes `ResearchWork` the canonical aggregate and has proposal approval create or link it. Every ResearchWork therefore required a proposal, an approved revision and a proposal decision.

The validated historical pilot import (RM-082, V1 implementation policies §6) brings in completed and archived research that never went through ResearchMAP. It has no proposal, no revision and no decision. The alternative to changing the aggregate would be to fabricate a proposal and an approval decision for each record, creating academic decisions that nobody made. That contradicts ADR-009 and the import non-goal "do not invent identities, rights or decisions".

## Decision

A ResearchWork has an `origin`:

- `PROPOSAL`: created by approving a proposal revision, as before. Proposal, revision and decision are required.
- `IMPORT`: created by committing an approved historical import batch. Proposal, revision and decision are null. The work names its import record instead, in `import_reference` (`<batch id>:<source id>`, unique).

A database check enforces exactly one of the two shapes. A trigger keeps `origin` and `import_reference` immutable, like the proposal provenance.

An imported work's workflow starts on the research type's `HISTORICAL_IMPORT` template (a template purpose beside `STANDARD`). It starts at Completed or Archived, so it can still be archived through the normal workflow. Its one historical document is an immutable SubmissionVersion bound at workflow revision 0, because no workflow step submitted it.

## Consequences

- Readers of a ResearchWork handle a null proposal. The API's work detail adds `origin` and returns null proposal fields for imports; the UI says the work was imported and links no proposal.
- Paths that reach a work through its proposal (proposal pages, decisions) always meet `PROPOSAL` works and assert it.
- Choosing "the active template for a research type" now also names a purpose. Standard research uses `STANDARD`.
- No review case, decision or proposal is created for imported history. Processing, metadata suggestions, search and graph projection follow the normal events after commit.
- Import provenance (batch, source identifier, original checksum and filename, importer, approver, decisions) lives in the `imports` module's tables. The audit trail names each step.

## Alternatives considered

- **Fabricated proposals and decisions per imported record:** rejected. It invents academic decisions and misattributes them.
- **A separate "historical record" aggregate:** rejected. It would duplicate ResearchWork's participants, workflow, documents, search and graph, against ADR-010's single canonical aggregate.

## Rollout and rollback

- Migration `20261018_0027` adds `origin` (default `PROPOSAL`, so existing works are unchanged), makes the proposal columns nullable under the check, adds the template purpose, and seeds the three historical-import templates.
- The downgrade is refused in production and refused while any imported work exists.
- A committed batch is undone only in development or test (`python -m app.imports.rollback`). In production the compensating step is to supersede the batch; nothing is deleted.

## Approval record

Accepted by the ResearchMAP project owner (decision owner) on 2026-10-03 as plan decision D1 of RM-082 ("approved with the defaults"), recorded on issue #40 before implementation.
