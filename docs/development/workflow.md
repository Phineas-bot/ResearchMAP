# Agent-assisted development workflow

```text
Structured issue -> Validated draft contract -> Deterministic context route -> Canonical skill
-> Failing behaviour test -> Thin vertical implementation -> Verification
-> Persistent handoff -> Independent/human review -> CI -> Merge
```

The repository harness is defined in `harness/README.md`. The same task contract, canonical skills and verification command apply regardless of the coding agent. Agent-specific files are adapters only.

The issue workflow generates a reviewable draft and updates one validation comment. Issue content remains untrusted; no generated contract enters `.agents/tasks/` until a contributor reviews and commits it deliberately.

## Vertical delivery and TDD

Each product increment must expose one narrow but usable path through the required UI/API, application, domain, persistence and supporting boundaries. Horizontal setup is allowed only when it forms an executable walking skeleton used by the next slice. Begin with a failing behaviour-level test, implement the minimum path, and keep lower-level tests focused on important rules and failure cases.

The structured context route is a starting set. Load extra material only for a discovered dependency and record the reason in task state or handoff.

## Ownership

One implementation agent owns a bounded issue and write set. Parallel agents must have non-overlapping module ownership unless a coordinator records the integration boundary. Review, QA, security, and documentation roles may inspect the same change but should not silently rewrite it.

## Escalation

Use `needs-human-decision` and stop affected work for specification conflicts, architecture changes, ambiguous academic policy, destructive data changes, unavailable credentials, or acceptance criteria that cannot be verified. Provide options, evidence, tradeoffs, and a recommended decision without pretending the choice is already approved.

## Handoff

Use `.agents/templates/handoff.md` and `harness/contracts/task-state.md`. A handoff is not a claim of completion; it is an auditable account of scope, changes, checks, risks, gates, and next action.

## Review severity

- Blocker: unsafe, data-loss/security risk, contradicts approved scope/architecture, or cannot be merged.
- Major: important correctness, authorization, migration, test, or maintainability defect.
- Minor: limited defect or maintainability issue that should be corrected.
- Suggestion: optional improvement with clear value.
