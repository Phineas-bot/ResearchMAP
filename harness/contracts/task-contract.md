# Task contract

A task is ready for autonomous implementation only when its contract is bounded and machine-validatable. GitHub issues may remain the human-facing record; a TOML contract supplies deterministic routing when needed.

## Contract fields

| Field | Meaning |
| --- | --- |
| `version` | Contract version; Harness V1 uses `1` |
| `id`, `title`, `type` | Stable identity and supported task type |
| `source_issue` | Optional URL of the human-facing GitHub issue |
| `goal`, `user_value` | Observable outcome and reason for it |
| `modules`, `write_scope` | Context-routing keys and owned paths |
| `scope`, `non_goals` | Explicit implementation boundary |
| `acceptance` | Testable behaviour, preferably Given/When/Then |
| `risk` | `low`, `medium`, `high`, or `critical` |
| `human_gates` | Approvals required by the risk policy |
| `context.required` | Exceptional context beyond deterministic routing |
| `skills` | Canonical procedures required for the task |
| `verification` | Commands or checks that judge completion |
| `dependencies`, `open_decisions` | Preconditions and unresolved choices |

Supported task types and modules are defined in `harness/context-map.toml`. Structured issue forms use these same fields. The issue workflow produces a draft and validation feedback, but a reviewed contract must still be deliberately committed before implementation.

## Readiness rules

- The change fits one focused pull request and one vertical outcome.
- Acceptance criteria are observable and do not prescribe unapproved architecture.
- Required context exists in the repository.
- Write ownership does not overlap another active task.
- High-risk tasks include `before_implementation` and `before_merge` gates.
- Critical tasks include `before_execution`; an agent must stop until authorization is recorded.
- Open product, academic or architecture decisions block affected implementation.

Validate a contract with:

```powershell
python tools/researchmap.py context --task path/to/task.toml
```

Generate a draft from a downloaded GitHub issues event with:

```powershell
python tools/researchmap.py draft-task --event event.json --output task.toml --feedback feedback.md
```
