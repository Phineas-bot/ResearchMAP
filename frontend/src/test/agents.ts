import type { AgentAction, AgentConnection } from "../features/agents/api";

export function preparedAction(
  overrides: Partial<AgentAction> = {},
): AgentAction {
  return {
    id: "action-1",
    connection_id: "connection-1",
    client_name: "Claude Code",
    role_code: "department_coordinator",
    role_name: "Department Coordinator",
    tool: "decide_proposal",
    description: "Prepare a decision on a submitted proposal revision.",
    method: "POST",
    path: "/api/v1/proposal-versions/v2/reviews",
    query: [],
    values: { decision: "approve", rationale: "Clear and feasible." },
    status: "pending",
    created_at: "2026-10-06T10:00:00Z",
    expires_at: "2026-10-07T10:00:00Z",
    decided_at: null,
    result_status: null,
    result: null,
    ...overrides,
  };
}

export const connection: AgentConnection = {
  id: "connection-1",
  client_name: "Claude Code",
  redirect_target: "http://localhost:33418",
  role_code: "researcher",
  role_name: "Researcher",
  can_write: true,
  created_at: "2026-10-05T09:00:00Z",
  last_used_at: "2026-10-06T09:30:00Z",
  status: "active",
};
