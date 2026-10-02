import { requestJson } from "../../api/client";

/** Advisory AI assistance (RM-081). Output is never authoritative. */
export type AssistanceState = "disabled" | "available" | "unavailable";
export type VersionTask =
  "SUMMARY" | "METADATA" | "RESEARCH_AREAS" | "VERSION_CHANGES";
export type AssistanceTask = VersionTask | "RELATED_WORK";
export type ReportStatus = "QUEUED" | "COMPLETE" | "UNAVAILABLE" | "NO_CHANGES";
export type StaleReason =
  | "NEWER_VERSION"
  | "SOURCE_CHANGED"
  | "MODEL_CHANGED"
  | "PROMPT_CHANGED"
  | "TAXONOMY_CHANGED";
export type UnsupportedReason =
  | "NO_DOCUMENT_EVIDENCE"
  | "VALUE_NOT_IN_CITED_PASSAGE"
  | "NOT_FOUND_IN_DOCUMENT";

export interface AssistanceStatus {
  state: AssistanceState;
  provider: string | null;
  model: string | null;
}

/** A span the server mapped from a cited passage, in RM-032's offset convention. */
export interface Evidence {
  reference: string;
  version_number: number;
  page_number: number | null;
  start_offset: number;
  end_offset: number;
  excerpt: string;
}

export interface Claim {
  kind:
    | "SUMMARY"
    | "METADATA"
    | "RESEARCH_AREA"
    | "VERSION_CHANGES"
    | "EXPLANATION";
  text: string | null;
  field: "TITLE" | "ABSTRACT" | "KEYWORDS" | null;
  keywords: string[] | null;
  research_area: { id: string; name: string } | null;
  confidence: "explicit" | "inferred" | "uncertain" | null;
  support: "SUPPORTED" | "UNSUPPORTED";
  unsupported_reason: UnsupportedReason | null;
  evidence: Evidence[];
}

export interface Provenance {
  provider: string;
  provider_locality: string;
  model: string;
  model_revision: string;
  prompt_template_id: string;
  prompt_template_version: number;
  policy_version: string;
  output_schema: string;
  output_schema_version: number;
  attempts: number;
}

export interface AssistanceReport {
  id: string;
  task: AssistanceTask;
  status: ReportStatus;
  unavailable_reason: string | null;
  version_number: number;
  compared_version_number: number | null;
  related_work: { id: string; title: string } | null;
  requested_by: { id: string; display_name: string };
  requested_at: string;
  completed_at: string | null;
  claims: Claim[];
  provenance: Provenance | null;
  passages: { used: number; total: number } | null;
  stale: boolean;
  stale_reasons: StaleReason[];
  limitations: string[];
}

export interface AssistanceList {
  state: AssistanceState;
  items: AssistanceReport[];
}

const API = "/api/v1";

export const assistanceKeys = {
  status: ["ai-assistance", "status"] as const,
  version: (versionId: string) =>
    ["submission-versions", versionId, "ai-assistance"] as const,
  related: (workId: string) =>
    ["research-works", workId, "ai-assistance", "related-work"] as const,
};

function writeHeaders(token: string, idempotencyKey: string) {
  return { "X-CSRF-Token": token, "Idempotency-Key": idempotencyKey };
}

export function getAssistanceStatus(signal?: AbortSignal) {
  return requestJson<AssistanceStatus>(`${API}/ai-assistance/status`, {
    signal,
  });
}

export function getVersionAssistance(versionId: string, signal?: AbortSignal) {
  return requestJson<AssistanceList>(
    `${API}/submission-versions/${versionId}/ai-assistance`,
    { signal },
  );
}

export function requestVersionAssistance(
  token: string,
  versionId: string,
  task: VersionTask,
  comparedVersionId: string | null,
  idempotencyKey: string,
) {
  return requestJson<AssistanceReport>(
    `${API}/submission-versions/${versionId}/ai-assistance`,
    {
      method: "POST",
      headers: writeHeaders(token, idempotencyKey),
      body: { task, compared_version_id: comparedVersionId },
      acceptedStatuses: [200, 202],
    },
  );
}

export function getRelatedWorkAssistance(workId: string, signal?: AbortSignal) {
  return requestJson<AssistanceList>(
    `${API}/research-works/${workId}/ai-assistance/related-work`,
    { signal },
  );
}

export function requestRelatedWorkAssistance(
  token: string,
  workId: string,
  relatedWorkId: string,
  idempotencyKey: string,
) {
  return requestJson<AssistanceReport>(
    `${API}/research-works/${workId}/ai-assistance/related-work`,
    {
      method: "POST",
      headers: writeHeaders(token, idempotencyKey),
      body: { related_work_id: relatedWorkId },
      acceptedStatuses: [200, 202],
    },
  );
}
