---
name: implement-tdd-slice
description: Implement a bounded behavior with focused tests once the request is clear and any risk-based human gate is satisfied.
---

# Implement a TDD slice

1. Confirm the goal and acceptance criteria are testable; labels and task files are irrelevant.
2. Start with the highest-value failing behavior, contract, or regression test when practical.
3. Implement the smallest path that makes the behavior pass.
4. Keep business rules in the owning module and cross module boundaries through public interfaces.
5. Cover applicable authorization, visibility, validation, failure, migration, accessibility, audit, and notification behavior.
6. Exercise the real entry point and stop only for a material conflict or unsatisfied high/critical-risk gate.

Do not scaffold unrelated future work. Finish with `verify-change`.
