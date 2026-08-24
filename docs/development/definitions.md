# Definition of Ready and Done

## Definition of Ready

An issue is agent-ready when it has a clear problem and goal, user story or technical outcome, relevant specification links, bounded affected modules, explicit acceptance criteria, non-goals, dependencies, data/API/UI/security impact, required tests, and identified unresolved decisions. It should fit one focused pull request.

## Definition of Done

- Acceptance criteria are demonstrably met.
- Required unit, integration, contract, component, and regression tests exist and pass.
- Formatting, linting, type checks, migration checks, and builds pass for affected areas.
- Authorization, visibility, error, empty, and loading states are covered where relevant.
- Migrations, seed/import changes, and rollback considerations are included.
- Public API, architecture, setup, and user-facing documentation are updated when affected.
- Security-sensitive changes received appropriate review.
- No secrets, generated artifacts, or unrelated changes are included.
- CI is green and an independent reviewer has no unresolved Blocker or Major findings.
- The handoff accurately lists validation performed and remaining limitations.
