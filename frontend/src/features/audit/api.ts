import { requestJson } from "../../api/client";

export interface AuditRecord {
  id: string;
  actor: {
    user_id: string | null;
    display_name: string | null;
    role: string | null;
  };
  action: string;
  target: { type: string; id: string | null };
  occurred_at: string;
  result: string;
  correlation_id: string | null;
  /** RM-098: the action came through the actor's connected agent. */
  via_agent: boolean;
}

export interface AuditPage {
  items: AuditRecord[];
  page: number;
  page_size: number;
  total: number;
}

/** RM-102: the search form's filters; the API also takes others. */
export interface AuditFilters {
  action: string;
  actor_role: string;
  actor_name: string;
}

export const auditKeys = {
  all: ["audit"] as const,
  search: (filters: AuditFilters) => ["audit", "search", filters] as const,
};

export function searchAudit(
  filters: AuditFilters,
  signal?: AbortSignal,
): Promise<AuditPage> {
  const params = new URLSearchParams({ page: "1", page_size: "50" });
  if (filters.action) params.set("action", filters.action);
  if (filters.actor_role) params.set("actor_role", filters.actor_role);
  if (filters.actor_name) params.set("actor_name", filters.actor_name);
  return requestJson<AuditPage>(`/api/v1/audit-records?${params}`, { signal });
}
