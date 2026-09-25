# Definition of Ready and Done

## Definition of Ready

Work is ready when:

- the desired outcome and observable acceptance criteria are understandable;
- required product or architecture decisions already exist;
- any real dependency needed to implement or verify the outcome is available;
- the affected risk can be classified.

An issue does not need an `agent-ready` label, task contract, state file, planning PR, exhaustive write-scope list, or duplicate verification section. If a reasonable implementation can proceed without inventing policy or architecture, begin.

## Definition of Done

- Acceptance criteria are demonstrably met.
- Relevant behavior and regression tests pass.
- Affected authorization, visibility, validation, failure, empty, loading, accessibility, migration, and rollback behavior is covered where applicable.
- Formatting, linting, type checks, builds, and migrations pass for affected areas.
- API, architecture, setup, and user-facing documentation are updated when behavior changed.
- No secrets, generated artifacts, or unrelated changes are included.
- Verification results and limitations are reported accurately.
- CI is green and required human review or risk approval is satisfied.
