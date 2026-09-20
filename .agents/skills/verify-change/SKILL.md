---
name: verify-change
description: Run and report deterministic ResearchMAP validation for a bounded change, including task-specific checks, Harness V1 tests, repository contracts, and explicit skipped-check evidence.
---

# Verify a change

1. Read the task's acceptance criteria and declared verification commands. A green generic suite does not replace task-specific evidence.
2. Run the narrowest relevant checks during development, then run `python tools/researchmap.py verify --scope all` before handoff when the environment permits.
3. Exercise applicable authorization, visibility, validation, failure, empty, migration, accessibility, and regression behaviour.
4. Record each exact command and result as `passed`, `failed`, `skipped`, or `not_run`. Include the reason and useful sanitized evidence for anything not passed.
5. Treat a missing tool, unavailable service, flaky test, or unexecuted check as an explicit limitation, never as success.
6. If verification changes repository files, inspect them and either justify them within scope or remove them safely before reporting.

Return a concise evidence table and a completion recommendation. Only CI and the required human reviewer may provide the final merge gate.
