---
name: plan-vertical-slice
description: Produce a short implementation plan for cross-layer, high-risk, or genuinely ambiguous work.
---

# Plan a vertical slice

1. Use the issue or user request as the source of the goal and acceptance criteria.
2. Read only the affected scoped instructions and specifications.
3. Identify the observable outcome, entry point, data effect, authorization boundary, failure behavior, and verification path.
4. Select the thinnest end-to-end path and the first useful failing test.
5. State dependencies, non-goals, rollback concerns, and any decision that truly requires a human.
6. Apply the risk gates in `harness/governance.md`.

Record the plan where the work is coordinated. Use a durable checkpoint when work must survive a long interruption.
