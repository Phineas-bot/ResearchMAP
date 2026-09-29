import { requestJson } from "../../api/client";

export interface Finding {
  ordinal: number;
  rule_id: string;
  rule_type: string;
  title: string;
  severity: string;
  outcome: "PASS" | "FAIL" | "NOT_EVALUATED";
  expected_value: Record<string, unknown>;
  actual_value: Record<string, unknown>;
  evidence: Record<string, unknown>;
  advisory_evidence: boolean;
}
export interface ComplianceRun {
  id: string;
  run_kind: "SUBMITTED" | "PRE_SUBMISSION";
  status:
    "QUEUED" | "PROCESSING" | "COMPLETE" | "FAILED" | "NO_APPLICABLE_STANDARD";
  retry_of_run_id: string | null;
  queued_at: string;
  findings: Finding[];
  can_retry: boolean;
  failure: { code: string; message: string; retryable: boolean } | null;
}
const API = "/api/v1";
export const complianceKeys = {
  list: (id: string) => ["submission-versions", id, "compliance"] as const,
};
export function getCompliance(id: string, signal?: AbortSignal) {
  return requestJson<{ submission_version_id: string; items: ComplianceRun[] }>(
    `${API}/submission-versions/${id}/compliance-reports`,
    { signal },
  );
}
export function requestCompliance(token: string, id: string) {
  return requestJson<ComplianceRun>(
    `${API}/submission-versions/${id}/compliance-checks`,
    {
      method: "POST",
      headers: {
        "X-CSRF-Token": token,
        "Idempotency-Key": crypto.randomUUID(),
      },
      acceptedStatuses: [200, 202],
    },
  );
}
export function retryCompliance(token: string, id: string) {
  return requestJson<ComplianceRun>(`${API}/compliance-runs/${id}/retries`, {
    method: "POST",
    headers: { "X-CSRF-Token": token, "Idempotency-Key": crypto.randomUUID() },
    acceptedStatuses: [200, 202],
  });
}
