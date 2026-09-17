---
name: persist-handoff
description: Persist a ResearchMAP task's verified outcome, decisions, risks, incomplete checks, and next action so another human or agent can continue without the original conversation.
---

# Persist a handoff

1. Reconcile the task contract, current diff, commits and verification evidence. State what exists, not what was intended.
2. Update the task state according to `harness/contracts/task-state.md` when a tracked state record is used.
3. Complete `.agents/templates/handoff.md` with changed files, source references, exact checks, failures or skips, risks, required human decisions and the recommended next action.
4. Persist durable design decisions in the appropriate canonical document or proposed ADR. Do not hide architecture decisions in the handoff.
5. Do not store private reasoning, credentials, sensitive document content, raw conversation transcripts or unsupported claims.
6. Mark `ready_for_review` only with verification evidence. Mark `completed` only after required human gates and CI are satisfied.

The result must let a new session understand the current repository state by reading tracked artifacts alone.
