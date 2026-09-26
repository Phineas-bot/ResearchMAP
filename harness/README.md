# ResearchMAP Agent Harness

The harness supports a direct, risk-aware delivery loop:

```text
Issue or user request -> preflight -> implementation and tests -> verification -> pull request
```

## Components

- `AGENTS.md` contains the project instructions and stop conditions.
- `harness/project.toml` configures portable repository validation.
- `harness/governance.md` defines risk-based human gates.
- `harness/import-boundaries.toml` defines backend module import surfaces.
- `.agents/skills/` contains concise execution procedures.
- `tools/harness.py` provides dependency-free validation, preflight and verification commands.

Project architecture and product policy remain in `AGENTS.md`, accepted ADRs and canonical documentation. The Python tool reads project-specific paths and rules from TOML, allowing the same core to be configured for another repository.

## Working loop

1. Read the issue or user request and confirm its observable acceptance criteria.
2. Read the root and nearest scoped instructions plus directly relevant specifications.
3. Classify risk using `harness/governance.md`.
4. Implement the smallest demonstrable outcome with focused tests.
5. Run task-specific checks and repository verification.
6. Record results, limitations and reviewer focus in the pull request or final response.

Use the checkpoint template under `.agents/templates/` when interrupted work needs durable continuation notes.

## Risk gates

| Risk | Start implementation | Merge |
| --- | --- | --- |
| Low | Proceed | Human review |
| Medium | Proceed | Human review |
| High | Approved plan | Human review |
| Critical | Approved plan and explicit execution authorization | Human review |

Inspect a gate with:

```powershell
python tools/harness.py preflight --risk medium
```

## Verification

```powershell
python tools/harness.py validate --target all
python tools/harness.py verify --scope all
```

Verification checks harness configuration, skills, required repository assets, configured file-set rules, Python module boundaries, whitespace and harness unit tests. Application-specific workflows run their own checks.

## Portability

To use the harness in another repository:

1. Copy `tools/harness.py` and the `harness/` configuration files.
2. Define that repository's instructions and required paths in `harness/project.toml`.
3. Keep product-specific rules in its `AGENTS.md` and documentation.
4. Add only the skills and boundary checks relevant to that project.
