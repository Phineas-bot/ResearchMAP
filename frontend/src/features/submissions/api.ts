import { requestJson } from "../../api/client";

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

/** Derived from the workflow by the server; READY needs uploads (RM-031). */
export type RequirementState =
  "UPCOMING" | "MISSING" | "READY" | "SUBMITTED" | "CORRECTIONS_REQUESTED";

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
  /** Always false until uploads exist. */
  file_attached: boolean;
}

export interface SubmissionList {
  /** False until the worker has created the work's submissions. */
  prepared: boolean;
  items: Submission[];
}

const API = "/api/v1";

export const submissionKeys = {
  outputs: (id: string) => ["research-works", id, "outputs"] as const,
  submissions: (id: string) => ["research-works", id, "submissions"] as const,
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
