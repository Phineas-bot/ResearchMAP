# Contributing to ResearchMap

All work is issue-driven and specification-led.

## Workflow

1. Confirm the issue satisfies the Definition of Ready.
2. Read the relevant baseline documents, accepted ADRs, and scoped agent instructions.
3. Create a correctly named branch or isolated worktree.
4. Record a short implementation plan in the issue or task.
5. Make the smallest complete change that satisfies the acceptance criteria.
6. Add or update tests and documentation.
7. Run relevant local checks.
8. Open a pull request using the repository template.
9. Obtain independent review and resolve blocking findings.
10. Merge only when required CI checks pass and human approval is present.

See `docs/development/workflow.md` for agent ownership and escalation rules.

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
