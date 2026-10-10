import { requestJson } from "../../api/client";

/** Counts with an optional minimum and maximum (RM-107). */
export type RangeRuleType =
  | "PDF_PAGE_COUNT"
  | "ABSTRACT_WORD_COUNT"
  | "KEYWORD_COUNT"
  | "MAIN_TEXT_WORD_COUNT";
export type RuleType =
  | "REQUIRED_SECTION"
  | "MIN_REFERENCE_COUNT"
  | "MAX_PDF_PAGE_COUNT"
  | RangeRuleType;
export type Severity = "INFO" | "WARNING" | "ERROR";
export type RuleOutcome = "PASS" | "FAIL" | "NOT_EVALUATED";
export type ComplianceStatus =
  "QUEUED" | "PROCESSING" | "COMPLETE" | "FAILED" | "NO_APPLICABLE_STANDARD";

/** Where RM-032 found the evidence: a page for a PDF, and character offsets. */
export interface EvidenceSpan {
  ordinal: number;
  page_number: number | null;
  start_offset: number;
  end_offset: number;
  validation_state: string;
}

export interface Finding {
  ordinal: number;
  rule_id: string;
  rule_type: RuleType;
  title: string;
  severity: Severity;
  outcome: RuleOutcome;
  expected_value: Record<string, unknown>;
  actual_value: Record<string, unknown>;
  evidence: { spans?: EvidenceSpan[] } & Record<string, unknown>;
  advisory_evidence: boolean;
}

export interface ComplianceRun {
  id: string;
  submission_version_id: string;
  standard_version_id: string | null;
  retry_of_run_id: string | null;
  run_kind: "SUBMITTED" | "PRE_SUBMISSION";
  status: ComplianceStatus;
  /** The time the standard was selected for: submission, or the request. */
  binding_time: string;
  queued_at: string;
  completed_at: string | null;
  findings: Finding[];
  can_retry: boolean;
  failure: { code: string; message: string; retryable: boolean } | null;
}

export interface ComplianceList {
  submission_version_id: string;
  items: ComplianceRun[];
}

const API = "/api/v1";

export const complianceKeys = {
  list: (versionId: string) =>
    ["submission-versions", versionId, "compliance"] as const,
};

export function getCompliance(versionId: string, signal?: AbortSignal) {
  return requestJson<ComplianceList>(
    `${API}/submission-versions/${versionId}/compliance-reports`,
    { signal },
  );
}

export function requestCompliance(
  token: string,
  versionId: string,
  idempotencyKey: string,
) {
  return requestJson<ComplianceRun>(
    `${API}/submission-versions/${versionId}/compliance-checks`,
    {
      method: "POST",
      headers: { "X-CSRF-Token": token, "Idempotency-Key": idempotencyKey },
      acceptedStatuses: [200, 202],
    },
  );
}

export function retryCompliance(
  token: string,
  runId: string,
  idempotencyKey: string,
) {
  return requestJson<ComplianceRun>(`${API}/compliance-runs/${runId}/retries`, {
    method: "POST",
    headers: { "X-CSRF-Token": token, "Idempotency-Key": idempotencyKey },
    acceptedStatuses: [200, 202],
  });
}
