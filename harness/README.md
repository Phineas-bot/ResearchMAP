# Lean Agent Harness V2

V2 keeps the useful guardrails and removes the workflow bureaucracy. A normal task now follows:

```text
Issue or user request -> short preflight -> implementation and tests -> verification -> PR
```

There is no required readiness label, generated task contract, state file, context-routing command, planning branch, or harness feedback comment.

## Portable core and project adapter

The portable core is:

- `tools/harness.py`: dependency-free validation, risk preflight, and verification;
- `harness/project.toml`: the small project adapter;
- `AGENTS.md`: project instructions and stop conditions;
- `.agents/skills/`: concise execution procedures.

To reuse the harness in another repository, copy the core files and replace the values and repository rules in `harness/project.toml`. Product architecture remains in that project's `AGENTS.md` and documentation rather than in the generic Python tool.

## Risk-based gates

| Risk | Start implementation | Merge |
| --- | --- | --- |
| Low | Immediately | Human review |
| Medium | Immediately | Human review |
| High | Approved plan required | Human review |
| Critical | Approved plan and explicit execution authorization | Human review |

Run an optional preflight summary with:

```powershell
python tools/harness.py preflight --risk medium
```

## Verification

```powershell
python tools/harness.py validate --target all
python tools/harness.py verify --scope all
```

The verifier checks the portable configuration, skill metadata, required repository assets, configured file-set rules, Python module boundaries, whitespace, and harness unit tests. Application-specific CI remains in its own workflows.

`tools/researchmap.py` remains only as a compatibility entry point for branches and documentation that still use the V1 command.

## Migration from V1

Existing `.agents/tasks/**` files are historical records. They are not read by V2 and do not control whether work may start. Existing issue forms may continue to collect useful detail, but `type:*` and `agent-ready` labels are metadata only. New work should record requirements in the issue and verification evidence in the implementation PR; create a checkpoint file only for a genuine long-running interruption.
