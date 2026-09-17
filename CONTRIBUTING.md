# Contributing to ResearchMap

All work is issue-driven and specification-led.

## Workflow

1. Confirm the issue or task contract satisfies the Definition of Ready.
2. Resolve its minimum safe context with `python tools/researchmap.py context --task <task.toml>` when a structured contract is present.
3. Create a correctly named branch or isolated worktree.
4. Apply `plan-vertical-slice` and record the bounded plan, risk gates, write ownership and non-goals.
5. Use `implement-tdd-slice` to deliver the smallest demonstrable end-to-end behaviour.
6. Add or update tests and documentation as part of that slice.
7. Run task-specific checks and `python tools/researchmap.py verify --scope all`.
8. Open a pull request using the repository template.
9. Obtain independent review and resolve blocking findings.
10. Persist the handoff and merge only when required CI checks and human gates pass.

See `harness/README.md` for the portable execution contract and `docs/development/workflow.md` for ownership and escalation rules.

## Commit messages

Use Conventional Commits, for example:

```text
feat(research-lifecycle): RM-012 add ResearchWork creation endpoint
fix(auth): RM-041 enforce department visibility
docs(adr): RM-106 propose document storage decision
```

Avoid mixed-purpose commits and meaningless messages such as `update` or `fix stuff`.

## Review expectations

Reviewers check specification fit, architecture boundaries, authorization, data migrations, tests, operational failure modes, documentation drift, and accidental secrets. Findings use Blocker, Major, Minor, or Suggestion severity.
