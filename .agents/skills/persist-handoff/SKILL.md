---
name: persist-handoff
description: Record concise continuation evidence only when work is interrupted or another contributor needs more than the branch, issue, and pull request already provide.
---

# Persist a handoff

1. Prefer the implementation PR or final response for ordinary completed work.
2. For interrupted work, record the goal, branch, important commits, changes, exact check results, limitation, and next action.
3. Store durable architecture decisions in canonical documentation or an ADR, not in the handoff.
4. Do not store credentials, sensitive content, raw conversations, private reasoning, or unsupported completion claims.

Use `.agents/templates/handoff.md` only when a tracked checkpoint adds real continuation value.
