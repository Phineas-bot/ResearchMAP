# Contributing to ResearchMap

All work is issue-driven and specification-led.

## Workflow

1. Confirm the issue or user request has a clear goal and observable acceptance criteria.
2. Read only the relevant specifications and nearest scoped `AGENTS.md`.
3. Classify risk; low and medium work may begin immediately, while high and critical work require the gates in `harness/governance.md`.
4. Create a correctly named branch or isolated worktree.
5. Deliver the smallest demonstrable behavior with focused tests.
6. Update affected documentation and migrations as part of the change.
7. Run task-specific checks and `python tools/harness.py verify --scope all`.
8. Open one implementation pull request and include exact verification evidence.
9. Obtain human review and resolve Blocker or Major findings before merge.

No readiness label, generated task contract, state file, or planning pull request is required. See `harness/README.md` for the portable workflow.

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
