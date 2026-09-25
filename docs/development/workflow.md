# Agent-assisted development workflow

```text
Issue or user request -> preflight -> failing behavior test -> bounded implementation
-> verification -> human review -> CI -> merge
```

## Intake

An issue is implementable when its goal and observable acceptance criteria are clear enough to test. Labels, generated TOML contracts, readiness PRs, and state files are not required. Ask one focused question only when a missing decision would materially change the implementation.

## Context

Read `AGENTS.md`, the nearest scoped instructions, and specifications directly relevant to the affected behavior. Follow a referenced dependency when necessary; do not preload the complete baseline.

## Risk

Low and medium-risk changes may begin immediately. High-risk work requires plan approval. Critical execution requires explicit authorization. See `harness/governance.md`.

## Delivery

Prefer one demonstrable vertical outcome. Begin with a behavior-level test when practical, implement the smallest useful path, and keep module internals behind public boundaries. Run focused checks during development and the repository verifier before handoff.

## Evidence and handoff

Record the changed behavior, exact verification results, limitations, and reviewer focus in the implementation PR or final response. A separate handoff or state file is optional and reserved for genuinely interrupted work.

Review findings use Blocker, Major, Minor, and Suggestion severity. Only Blocker and Major findings prevent approval.
