import { useQuery } from "@tanstack/react-query";

import { isApiProblemError, requestJson } from "../../api/client";

/** Types mirror docs/api/agent-access.md and backend/app/agents/routes.py (RM-098). */
export interface AgentAuthorization {
  client_name: string | null;
  /** Where the browser returns after an answer: scheme and host only. */
  redirect_target: string;
  requested_write: boolean;
  expires_at: string;
}

export interface AgentConnection {
  id: string;
  client_name: string | null;
  redirect_target: string;
  role_code: string;
  role_name: string;
  can_write: boolean;
  created_at: string;
  last_used_at: string | null;
  status: "active" | "role_ended" | "expired";
}

export type AgentActionStatus =
  | "pending"
  | "running"
  | "completed"
  | "failed"
  | "declined"
  | "expired"
  | "cancelled"
  /** The server stopped mid-run and the connection has ended: the outcome is unknown. */
  | "interrupted";

export interface AgentAction {
  id: string;
  connection_id: string;
  client_name: string | null;
  /** The role the action runs in: the connection's. */
  role_code: string;
  role_name: string;
  tool: string;
  description: string;
  method: string;
  path: string;
  query: [string, string][];
  /** The request's values, with secrets hidden. */
  values: unknown;
  status: AgentActionStatus;
  created_at: string;
  expires_at: string;
  decided_at: string | null;
  /** Confirmed, but still running after the run lease: the server stopped mid-run. */
  stalled: boolean;
  attempts: number;
  /** Pending, or stalled: confirming then sends the same request again. */
  can_confirm: boolean;
  can_decline: boolean;
  result_status: number | null;
  result: unknown;
}

const API = "/api/v1";

export const agentKeys = {
  all: ["agents"] as const,
  authorization: (token: string) => ["agents", "authorization", token] as const,
  connections: ["agents", "connections"] as const,
  pending: ["agents", "pending"] as const,
  action: (id: string) => ["agents", "action", id] as const,
};

function csrf(token: string): Record<string, string> {
  return { "X-CSRF-Token": token };
}

export function describeAuthorization(
  token: string,
  csrfToken: string,
): Promise<AgentAuthorization> {
  return requestJson<AgentAuthorization>(`${API}/agent-authorizations/lookup`, {
    method: "POST",
    body: { token },
    headers: csrf(csrfToken),
  });
}

/** The user allows the agent; the answer is where to send the browser back. */
export function approveAuthorization(
  token: string,
  roleAssignmentId: string,
  allowWrite: boolean,
  csrfToken: string,
): Promise<{ redirect_to: string }> {
  return requestJson(`${API}/agent-authorizations/approve`, {
    method: "POST",
    body: {
      token,
      role_assignment_id: roleAssignmentId,
      allow_write: allowWrite,
    },
    headers: csrf(csrfToken),
  });
}

export function denyAuthorization(
  token: string,
  csrfToken: string,
): Promise<{ redirect_to: string }> {
  return requestJson(`${API}/agent-authorizations/deny`, {
    method: "POST",
    body: { token },
    headers: csrf(csrfToken),
  });
}

export function getConnections(
  signal?: AbortSignal,
): Promise<{ items: AgentConnection[] }> {
  return requestJson(`${API}/agent-connections`, { signal });
}

/** The user's connections; it fails with `agent_access_disabled` while agent access is off. */
export function useAgentAccess() {
  return useQuery({
    queryKey: agentKeys.connections,
    queryFn: ({ signal }) => getConnections(signal),
    retry: false,
    staleTime: 60_000,
  });
}

export function disconnect(id: string, csrfToken: string): Promise<void> {
  return requestJson<void>(`${API}/agent-connections/${id}`, {
    method: "DELETE",
    headers: csrf(csrfToken),
  });
}

export function getPendingActions(
  signal?: AbortSignal,
): Promise<{ items: AgentAction[] }> {
  return requestJson(`${API}/agent-actions?pending=true`, { signal });
}

export function getAction(
  id: string,
  signal?: AbortSignal,
): Promise<AgentAction> {
  return requestJson<AgentAction>(`${API}/agent-actions/${id}`, { signal });
}

export function confirmAction(
  id: string,
  csrfToken: string,
): Promise<AgentAction> {
  return requestJson<AgentAction>(`${API}/agent-actions/${id}/confirm`, {
    method: "POST",
    headers: csrf(csrfToken),
  });
}

export function declineAction(
  id: string,
  csrfToken: string,
): Promise<AgentAction> {
  return requestJson<AgentAction>(`${API}/agent-actions/${id}/decline`, {
    method: "POST",
    headers: csrf(csrfToken),
  });
}

/** The approved consent wording (owner's decision of 6 October 2026, ADR-016). */
export const RESPONSIBILITY =
  "Your agent can do anything your role can do. Decisions it prepares (approvals, rejections, reviews, publication, validations, assignments, and account and role changes) run only after you confirm each one here. What your agent reads leaves ResearchMAP and goes to the provider you chose, including other people's work your role can see. You are responsible for what your agent reads and does.";

export function agentName(clientName: string | null): string {
  return clientName ?? "An unnamed agent";
}

/** Agent access answers 404 with this code while a deployment has it off. */
export function isAgentAccessOff(error: unknown): boolean {
  return isApiProblemError(error) && error.code === "agent_access_disabled";
}
