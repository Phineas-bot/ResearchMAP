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

export interface AuditFilters {
  action: string;
  target_id: string;
  correlation_id: string;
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
  if (filters.target_id) params.set("target_id", filters.target_id);
  if (filters.correlation_id)
    params.set("correlation_id", filters.correlation_id);
  return requestJson<AuditPage>(`/api/v1/audit-records?${params}`, { signal });
}
