---
name: implement-tdd-slice
description: Implement an approved ResearchMAP vertical slice with behaviour-first tests across the minimum necessary UI, API, domain, persistence, and supporting boundaries.
---

# Implement a TDD slice

Use after `plan-vertical-slice` has produced a ready plan and all required gates are satisfied.

1. Start from an acceptance, contract, or integration test that expresses the slice's observable behaviour and fails for the intended reason.
2. Add focused domain or component tests for authorization, visibility, validation, immutability, failure states, and regressions that the slice exposes.
3. Implement the smallest path that makes the next failing test pass. Do not scaffold unrelated modules or complete horizontal layers for future work.
4. Keep business rules inside the owning module. Use public application interfaces for cross-module coordination and adapters for external providers.
5. Refactor only while the tests remain green. Preserve API, migration, audit, notification, accessibility, and rollback obligations from the task.
6. Exercise the demonstrable end-to-end path. If the task is a walking skeleton, prove that the request crosses the real process boundaries named in the contract.
7. Stop on an architecture conflict, an unsatisfied human gate, overlapping write ownership, or a test that cannot express the accepted requirement.

Do not call the slice complete; `verify-change` and the repository Definition of Done make that judgment.
