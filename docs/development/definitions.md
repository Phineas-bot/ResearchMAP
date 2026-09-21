# Definition of Ready and Done

## Definition of Ready

An issue is agent-ready when it has a clear problem, goal and user value; relevant specification links; bounded modules and write ownership; explicit acceptance criteria and non-goals; dependencies; data/API/UI/security impact; a risk level and required human gates; required context and skills; verification commands; and identified unresolved decisions. It should fit one focused pull request and one demonstrable vertical outcome. The executable format is defined in `harness/contracts/task-contract.md`.

## Definition of Done

- Acceptance criteria are demonstrably met.
- The vertical slice can be exercised through its declared entry point and persistence/integration boundaries.
- Required unit, integration, contract, component, and regression tests exist and pass.
- Formatting, linting, type checks, migration checks, and builds pass for affected areas.
- Authorization, visibility, error, empty, and loading states are covered where relevant.
- Migrations, seed/import changes, and rollback considerations are included.
- Public API, architecture, setup, and user-facing documentation are updated when affected.
- Security-sensitive changes received appropriate review.
- No secrets, generated artifacts, or unrelated changes are included.
- CI is green and an independent reviewer has no unresolved Blocker or Major findings.
- Required human gates are satisfied.
- The task state and handoff accurately list validation performed, remaining limitations and the next action.

For ResearchMAP V1, readiness and completion also apply the approved workflow,
demonstration, publication, provider-egress, retention and pilot-import decisions
in [V1 implementation policies](../product/v1-implementation-policies.md).
