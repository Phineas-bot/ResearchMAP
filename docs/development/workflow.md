# Agent-assisted development workflow

```text
Approved baseline -> Agent-ready issue -> Isolated branch/worktree
-> Plan -> Implement + tests -> Self-check -> Independent review
-> Human architecture/product review -> CI -> Merge
```

## Ownership

One implementation agent owns a bounded issue and write set. Parallel agents must have non-overlapping module ownership unless a coordinator records the integration boundary. Review, QA, security, and documentation roles may inspect the same change but should not silently rewrite it.

## Escalation

Use `needs-human-decision` and stop affected work for specification conflicts, architecture changes, ambiguous academic policy, destructive data changes, unavailable credentials, or acceptance criteria that cannot be verified. Provide options, evidence, tradeoffs, and a recommended decision without pretending the choice is already approved.

## Handoff

Use `.agents/templates/handoff.md`. A handoff is not a claim of completion; it is an auditable account of scope, changes, checks, risks, and next action.

## Review severity

- Blocker: unsafe, data-loss/security risk, contradicts approved scope/architecture, or cannot be merged.
- Major: important correctness, authorization, migration, test, or maintainability defect.
- Minor: limited defect or maintainability issue that should be corrected.
- Suggestion: optional improvement with clear value.
