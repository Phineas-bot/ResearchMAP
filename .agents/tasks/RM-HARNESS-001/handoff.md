# Agent handoff

## Issue and goal

`RM-HARNESS-001` establishes the portable ResearchMAP Agent Harness V1 without replacing the approved product baseline, ADRs, agent roles or CI foundation.

## Task contract, status, owner, and branch

- Contract: `.agents/tasks/RM-HARNESS-001/task.toml`
- State: `ready_for_review`
- Owner: implementation agent
- Branch: `feat/rm-001-agent-harness-v1`
- Risk: medium
- Outstanding gate: human approval before merge

## What changed

- Added versioned task, context, risk and task-state contracts.
- Added deterministic context routing and a standard-library Python verifier.
- Added five canonical engineering skills under `.agents/skills/`.
- Added thin Claude Code adapters and a root `CLAUDE.md` import; product policy remains canonical in `AGENTS.md`.
- Changed the delivery workflow to bounded vertical slices driven by behaviour-level tests.
- Connected task contracts, skills, verification and persistent state to templates, issue forms, CODEOWNERS and CI.

## Files changed

- Harness contracts and examples: `harness/`
- Canonical procedures and adapters: `.agents/skills/`, `.claude/skills/`, `CLAUDE.md`
- Executable control plane and tests: `tools/researchmap.py`, `tests/harness/`
- Persistent task evidence: `.agents/tasks/RM-HARNESS-001/`
- Repository instructions and workflow: `AGENTS.md`, `README.md`, `CONTRIBUTING.md`, `docs/development/`
- Governance integration: `.github/`, `.agents/templates/`, `scripts/validate-repository.ps1`

## Decisions and specification references

- The current ResearchMAP baseline and 13 ADRs remain authoritative and unchanged.
- TOML plus Python 3.11 standard-library tooling avoids a new runtime dependency.
- `.agents/skills/` is the canonical procedure location; provider-specific discovery files are replaceable adapters.
- Deterministic file routing is used before considering retrieval or AI-selected context.
- See `harness/README.md`, `harness/governance.md` and `docs/development/workflow.md`.

## Validation performed

| Command/check | Result |
| --- | --- |
| Structured context route for `RM-HARNESS-001` | Passed; eight unique files and five skills |
| `python3 tools/researchmap.py verify --scope all` | Passed; seven tests plus repository contract |
| Skill creator `quick_validate.py` on ten skill packages | Passed |
| Python compilation | Passed |
| Parse all `.github` YAML | Passed |
| `git diff --check` | Passed |

## Not run or incomplete

- Remote GitHub Actions have not run yet; they begin after the branch is published.
- No ResearchMAP product feature is implemented by this harness change.
- No autonomous orchestration, vector memory, automatic merge or deployment is included.

## Known risks and limitations

- Native provider discovery conventions may evolve. Their thin adapters and validator isolate that change.
- Context quality depends on maintaining `harness/context-map.toml` when modules or canonical documents change.
- Application-level architecture fitness checks will be added as executable application boundaries appear.

## Human decisions required

- Review and approve the Harness V1 pull request before merge.

## Task-state record

`.agents/tasks/RM-HARNESS-001/state.toml`

## Recommended next action

Publish the branch, let CI verify the same command, resolve review findings, and merge only after the human gate is satisfied.
