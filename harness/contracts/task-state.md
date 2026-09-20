# Task-state contract

Task state preserves the facts another human or agent needs to continue without the original conversation.

## Required state

- contract version, task identifier and task-contract path;
- status, owner, branch and update timestamp;
- completed acceptance criteria;
- changed files;
- commands/checks with `passed`, `failed`, `skipped`, or `not_run` results;
- durable decisions and their source references;
- risks, blockers and human decisions required;
- one or more recommended next actions.

Supported statuses are `planned`, `in_progress`, `blocked`, `verification_failed`, `ready_for_review`, and `completed`.

`ready_for_review` and `completed` records must contain verification evidence. A task cannot become `completed` while a check is failed, a required check is not run, or a human gate remains unresolved.

Persist conclusions and evidence, not private reasoning, credentials, personal data, uploaded research contents or a copy of the conversation. See `harness/examples/state.toml` for the executable example and `.agents/templates/handoff.md` for the human-readable handoff.
