---
name: plan-vertical-slice
description: Convert a ready ResearchMAP feature or technical task into one bounded, demonstrable vertical slice with explicit context, ownership, tests, risk gates, and non-goals.
---

# Plan a vertical slice

Use this before implementing product behaviour or a cross-layer engineering increment.

1. Validate the task against `harness/contracts/task-contract.md`. Do not repair ambiguous product or academic policy by guessing.
2. Run `python tools/researchmap.py context --task <task.toml>` when a structured contract exists. Read the returned context and the nearest scoped `AGENTS.md`; expand context only for a discovered dependency and record why.
3. Confirm the risk level and required human gates in `harness/governance.md`. Stop when a gate has not been satisfied.
4. State the single observable outcome, actors, entry point, persistence effect, authorization boundary, audit/notification effect, and failure behaviour.
5. Define the thinnest end-to-end path that demonstrates that outcome. Preserve module boundaries; crossing layers does not authorize coupling domain internals.
6. Order tests from acceptance or contract behaviour down to the smallest useful domain and component tests. Identify the first intentionally failing test.
7. Record write ownership, dependencies, non-goals, verification commands, rollback concerns, and a demonstration path.

The plan is ready only when another agent can implement it without loading unrelated baselines or inventing a decision.
