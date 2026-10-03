import { ApiProblemError, requestJson } from "../../api/client";

/** Validated historical pilot import (RM-082). */
export type BatchState =
  "STAGED" | "VALIDATED" | "APPROVED" | "REJECTED" | "COMMITTED" | "SUPERSEDED";
export type RecordStatus =
  "PENDING" | "VALID" | "BLOCKED" | "EXCLUDED" | "COMMITTED";
export type FileState = "MISSING" | "PENDING_SCAN" | "CLEAN" | "INFECTED";

export interface Ref {
  id: string;
  display_name: string;
}

export interface Issue {
  code: string;
  field: string;
  subject: string | null;
  message: string;
}

export interface NamedPerson {
  role: "lead" | "co_researcher" | "supervisor";
  name: string;
  email: string;
  account: Ref | null;
}

export interface ImportRecord {
  id: string;
  ordinal: number;
  source_id: string;
  title: string;
  research_type: string;
  academic_year: string;
  work_status: "completed" | "archived";
  abstract: string | null;
  keywords: string[];
  status: RecordStatus;
  issues: Issue[];
  people: NamedPerson[];
  research_areas: { label: string; area: Ref | null }[];
  file: {
    filename: string;
    declared_sha256: string;
    state: FileState;
    sha256: string | null;
    size_bytes: number | null;
    media_type: string | null;
    scanned_at: string | null;
  };
  reconciliations: {
    id: string;
    kind: string;
    subject: string;
    decision: string;
    target: Ref | null;
    rationale: string | null;
    decided_by: Ref;
    decided_at: string;
  }[];
  result: {
    research_work_id: string;
    submission_version_id: string;
    processing: string;
    search: string;
    graph: string;
  } | null;
}

export interface BatchSummary {
  id: string;
  label: string;
  department: { id: string; code: string; name: string };
  state: BatchState;
  record_count: number;
  created_by: Ref;
  created_at: string;
  updated_at: string;
}

export interface Batch extends BatchSummary {
  schema_version: string;
  manifest_sha256: string;
  validation_digest: string | null;
  validated_at: string | null;
  approval: {
    outcome: "APPROVED" | "REJECTED";
    rationale: string;
    validation_digest: string;
    decided_by: Ref;
    decided_as_role: string;
    decided_at: string;
  } | null;
  committed_by: Ref | null;
  committed_at: string | null;
  superseded_by: Ref | null;
  superseded_at: string | null;
  supersession_rationale: string | null;
  dry_run: {
    research_works: number;
    documents: number;
    co_researchers: number;
    supervisors: number;
    research_area_links: number;
    excluded: number;
    blocked: number;
    pending: number;
  };
  can: {
    stage: boolean;
    validation: boolean;
    decide: boolean;
    commit: boolean;
    supersede: boolean;
  };
  records: ImportRecord[];
}

export interface Reconciliation {
  kind: "PERSON" | "RESEARCH_AREA" | "DUPLICATE" | "RECORD";
  subject: string;
  decision: "MAPPED" | "NOT_DUPLICATE" | "EXCLUDED" | "INCLUDED";
  target_id?: string | null;
  rationale?: string | null;
}

const API = "/api/v1";

export const importKeys = {
  all: ["import-batches"] as const,
  list: () => ["import-batches", "list"] as const,
  batch: (batchId: string) => ["import-batches", batchId] as const,
  people: (batchId: string, query: string) =>
    ["import-batches", batchId, "people", query] as const,
  areas: (batchId: string) => ["import-batches", batchId, "areas"] as const,
};

function writeHeaders(
  token: string,
  idempotencyKey?: string,
): Record<string, string> {
  const headers: Record<string, string> = { "X-CSRF-Token": token };
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  return headers;
}

export function listBatches(signal?: AbortSignal) {
  return requestJson<{ items: BatchSummary[] }>(`${API}/import-batches`, {
    signal,
  });
}

export function getBatch(batchId: string, signal?: AbortSignal) {
  return requestJson<Batch>(`${API}/import-batches/${batchId}`, { signal });
}

export function stageBatch(
  token: string,
  idempotencyKey: string,
  body: { department_id: string; label: string; manifest: unknown },
) {
  return requestJson<Batch>(`${API}/import-batches`, {
    method: "POST",
    headers: writeHeaders(token, idempotencyKey),
    body,
    acceptedStatuses: [200, 201],
  });
}

export async function uploadRecordFile(
  token: string,
  recordId: string,
  file: File,
): Promise<Batch> {
  const form = new FormData();
  form.append("file", file, file.name);
  const response = await fetch(`${API}/import-records/${recordId}/file`, {
    method: "POST",
    headers: { Accept: "application/json", "X-CSRF-Token": token },
    body: form,
    credentials: "same-origin",
  });
  const payload: unknown = await response.json().catch(() => undefined);
  if (response.status === 200) return payload as Batch;
  const problem = payload as
    | {
        error?: {
          code: string;
          message: string;
          details?: Record<string, unknown>;
          request_id?: string;
        };
      }
    | undefined;
  throw new ApiProblemError({
    code: problem?.error?.code ?? "upload_failed",
    message:
      problem?.error?.message ??
      `The file couldn't be uploaded (status ${response.status}).`,
    details: problem?.error?.details ?? {},
    request_id: problem?.error?.request_id ?? "unavailable",
  });
}

export function reconcile(
  token: string,
  recordId: string,
  body: Reconciliation,
) {
  return requestJson<Batch>(
    `${API}/import-records/${recordId}/reconciliations`,
    {
      method: "POST",
      headers: writeHeaders(token),
      body,
      acceptedStatuses: [201],
    },
  );
}

export function validateBatch(token: string, batchId: string) {
  return requestJson<Batch>(`${API}/import-batches/${batchId}/validation`, {
    method: "POST",
    headers: writeHeaders(token),
  });
}

export function decideBatch(
  token: string,
  batchId: string,
  idempotencyKey: string,
  body: { outcome: "APPROVED" | "REJECTED"; rationale: string },
) {
  return requestJson<Batch>(`${API}/import-batches/${batchId}/decisions`, {
    method: "POST",
    headers: writeHeaders(token, idempotencyKey),
    body,
    acceptedStatuses: [200, 201],
  });
}

export function commitBatch(token: string, batchId: string) {
  return requestJson<Batch>(`${API}/import-batches/${batchId}/commit`, {
    method: "POST",
    headers: writeHeaders(token),
    acceptedStatuses: [200, 201],
  });
}

export function supersedeBatch(
  token: string,
  batchId: string,
  rationale: string,
) {
  return requestJson<Batch>(`${API}/import-batches/${batchId}/supersession`, {
    method: "POST",
    headers: writeHeaders(token),
    body: { rationale },
  });
}

export function searchPeople(
  batchId: string,
  query: string,
  signal?: AbortSignal,
) {
  return requestJson<{
    items: { id: string; display_name: string; email: string }[];
  }>(`${API}/import-batches/${batchId}/people?q=${encodeURIComponent(query)}`, {
    signal,
  });
}

export function listAreas(batchId: string, signal?: AbortSignal) {
  return requestJson<{ items: Ref[] }>(
    `${API}/import-batches/${batchId}/research-areas`,
    { signal },
  );
}
