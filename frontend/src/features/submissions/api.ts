import {
  type ApiProblem,
  ApiProblemError,
  requestJson,
} from "../../api/client";

export type OutputType =
  | "THESIS"
  | "DISSERTATION"
  | "ARTICLE"
  | "DATASET"
  | "SOFTWARE"
  | "POSTER"
  | "PRESENTATION";

export const OUTPUT_TYPE_LABELS: Record<OutputType, string> = {
  THESIS: "Thesis",
  DISSERTATION: "Dissertation",
  ARTICLE: "Article",
  DATASET: "Dataset",
  SOFTWARE: "Software",
  POSTER: "Poster",
  PRESENTATION: "Presentation",
};

export interface ResearchOutput {
  id: string;
  research_work_id: string;
  output_type: OutputType;
  title: string;
  description: string | null;
  created_by: { id: string; display_name: string };
  created_at: string;
}

export interface OutputList {
  items: ResearchOutput[];
  /** The types this work's research type allows. */
  allowed_types: OutputType[];
  /** Whether the caller may add outputs now. */
  can_create: boolean;
}

/** Derived from the workflow and the uploaded versions by the server. */
export type RequirementState =
  "UPCOMING" | "MISSING" | "READY" | "SUBMITTED" | "CORRECTIONS_REQUESTED";

export type ScanStatus = "PENDING_SCAN" | "CLEAN" | "INFECTED";

/** One immutable uploaded file. Only a clean version can be downloaded or submitted. */
export interface SubmissionVersion {
  id: string;
  submission_id: string;
  version_number: number;
  original_filename: string;
  media_type: string;
  size_bytes: number;
  /** The full SHA-256 of the stored bytes: 64 hexadecimal characters. */
  sha256: string;
  uploaded_by: { id: string; display_name: string };
  uploaded_at: string;
  scan_status: ScanStatus;
  /** Still pending, and the scanner has failed at least once; it keeps retrying. */
  scan_unavailable: boolean;
  /** A submission step bound this exact version. */
  submitted: boolean;
  can_download: boolean;
}

export interface Submission {
  id: string;
  research_work_id: string;
  requirement: { code: string; label: string };
  stage: { code: string; name: string };
  state: RequirementState;
  submitted_at: string | null;
  /** The review stage whose correction request reopened it. */
  corrections_from: string | null;
  is_next: boolean;
  /** Whether the viewer may upload a version now. */
  can_upload: boolean;
  /** The version the latest submission step bound; null for work submitted before files. */
  submitted_version_id: string | null;
  /** While open: the newest clean version of this round, which submitting would bind. */
  submittable_version_id: string | null;
  /** The versions the viewer may see, newest first. */
  versions: SubmissionVersion[];
}

export type FileKind = "pdf" | "docx";

export interface SubmissionList {
  /** False until the worker has created the work's submissions. */
  prepared: boolean;
  items: Submission[];
  upload_policy: { max_bytes: number; allowed_types: FileKind[] };
}

export interface Submitted {
  research_work_id: string;
  submission_id: string;
  submission_version_id: string;
  action: string;
  workflow_revision: number;
  submitted_at: string;
}

export type ProcessingStatus =
  "QUEUED" | "PROCESSING" | "RETRYING" | "COMPLETE" | "PARTIAL" | "FAILED";

export interface ProcessingRun {
  id: string;
  submission_version_id: string;
  retry_of_run_id: string | null;
  status: ProcessingStatus;
  warnings: string[];
  failure: { code: string; message: string; retryable: boolean } | null;
  artifacts: {
    text_sha256: string | null;
    page_count: number | null;
    character_count: number | null;
    section_count: number | null;
    reference_count: number | null;
    chunk_count: number | null;
    active_for_retrieval: boolean;
  };
  queued_at: string;
  started_at: string | null;
  completed_at: string | null;
  can_retry: boolean;
}

export interface ProcessingSummary {
  submission_version_id: string;
  current: ProcessingRun | null;
  runs: ProcessingRun[];
}

const API = "/api/v1";

/** Where the browser downloads a clean version's original file. */
export function versionFileUrl(versionId: string): string {
  return `${API}/submission-versions/${versionId}/file`;
}

/** Where the browser shows a clean PDF version, checked like a download (RM-103). */
export function versionViewUrl(versionId: string): string {
  return `${API}/submission-versions/${versionId}/view`;
}

export const PDF_MEDIA_TYPE = "application/pdf";

export const submissionKeys = {
  outputs: (id: string) => ["research-works", id, "outputs"] as const,
  submissions: (id: string) => ["research-works", id, "submissions"] as const,
  processing: (versionId: string) =>
    ["submission-versions", versionId, "processing"] as const,
};

export function getOutputs(
  id: string,
  signal?: AbortSignal,
): Promise<OutputList> {
  return requestJson<OutputList>(`${API}/research-works/${id}/outputs`, {
    signal,
  });
}

export function getSubmissions(
  id: string,
  signal?: AbortSignal,
): Promise<SubmissionList> {
  return requestJson<SubmissionList>(
    `${API}/research-works/${id}/submissions`,
    { signal },
  );
}

export function getProcessing(
  versionId: string,
  signal?: AbortSignal,
): Promise<ProcessingSummary> {
  return requestJson<ProcessingSummary>(
    API + "/submission-versions/" + versionId + "/processing",
    { signal },
  );
}

export function retryProcessing(
  csrfToken: string,
  runId: string,
  idempotencyKey: string,
): Promise<ProcessingRun> {
  return requestJson<ProcessingRun>(
    API + "/processing-runs/" + runId + "/retries",
    {
      method: "POST",
      headers: {
        "X-CSRF-Token": csrfToken,
        "Idempotency-Key": idempotencyKey,
      },
      acceptedStatuses: [200, 201],
    },
  );
}

/** Record an output; a retry with the same key returns the recorded one. */
export function createOutput(
  csrfToken: string,
  id: string,
  request: {
    outputType: OutputType;
    title: string;
    description: string;
    idempotencyKey: string;
  },
): Promise<ResearchOutput> {
  return requestJson<ResearchOutput>(`${API}/research-works/${id}/outputs`, {
    method: "POST",
    headers: {
      "X-CSRF-Token": csrfToken,
      "Idempotency-Key": request.idempotencyKey,
    },
    body: {
      output_type: request.outputType,
      title: request.title,
      description:
        request.description.trim() === "" ? null : request.description,
    },
    acceptedStatuses: [200, 201],
  });
}

type ProblemBody = {
  error: Pick<ApiProblem, "code" | "message"> & Partial<ApiProblem>;
};

function isProblem(value: unknown): value is ProblemBody {
  if (typeof value !== "object" || value === null || !("error" in value)) {
    return false;
  }
  const error = (value as { error: unknown }).error;
  if (typeof error !== "object" || error === null) return false;
  const { code, message } = error as Record<string, unknown>;
  return typeof code === "string" && typeof message === "string";
}

/**
 * Upload the next version as multipart form data. The browser sets the boundary; a
 * retry with the same key and file returns the version already recorded.
 */
export async function uploadVersion(
  csrfToken: string,
  submissionId: string,
  request: { file: File; idempotencyKey: string },
): Promise<SubmissionVersion> {
  const form = new FormData();
  form.append("file", request.file, request.file.name);
  const response = await fetch(`${API}/submissions/${submissionId}/versions`, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "X-CSRF-Token": csrfToken,
      "Idempotency-Key": request.idempotencyKey,
    },
    body: form,
    credentials: "same-origin",
  });
  const payload: unknown = await response.json().catch(() => undefined);
  if (response.status === 200 || response.status === 201) {
    return payload as SubmissionVersion;
  }
  if (isProblem(payload)) {
    throw new ApiProblemError({
      code: payload.error.code,
      message: payload.error.message,
      details: payload.error.details ?? {},
      request_id: payload.error.request_id ?? "unavailable",
    });
  }
  // The proxy answers these itself, without the API's problem body.
  const proxy: Partial<Record<number, [string, string]>> = {
    413: ["file_too_large", "This file is too large to upload."],
    429: [
      "upload_rate_limited",
      "Too many uploads from this connection. Try again in a few minutes.",
    ],
  };
  const [code, message] = proxy[response.status] ?? [
    "unexpected_response",
    `The API returned an unexpected status (${response.status}).`,
  ];
  throw new ApiProblemError({
    code,
    message,
    details: { status: response.status },
    request_id: response.headers.get("X-Request-ID") ?? "unavailable",
  });
}

/** Submit the deliverable: the workflow moves on with this exact clean version bound. */
export function submitVersion(
  csrfToken: string,
  submissionId: string,
  request: {
    versionId: string;
    action: string;
    workflowRevision: number;
    comment: string;
    idempotencyKey: string;
  },
): Promise<Submitted> {
  return requestJson<Submitted>(`${API}/submissions/${submissionId}/submit`, {
    method: "POST",
    headers: {
      "X-CSRF-Token": csrfToken,
      "Idempotency-Key": request.idempotencyKey,
    },
    body: {
      submission_version_id: request.versionId,
      action: request.action,
      workflow_revision: request.workflowRevision,
      comment: request.comment.trim() === "" ? null : request.comment,
    },
    acceptedStatuses: [200, 201],
  });
}
