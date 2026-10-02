import { requestJson } from "../../api/client";
import type { ResearchOutput, SubmissionList } from "../submissions/api";

export type MetadataField =
  | "TITLE"
  | "PUBLIC_SUMMARY"
  | "RESEARCH_TYPE"
  | "OUTPUT_TYPE"
  | "FACULTY"
  | "DEPARTMENT";
export type EmbargoScope = "NONE" | "FULL_TEXT" | "ALL_CONTENT";
export type PublicationState = "PENDING" | "APPROVED" | "REJECTED";
export type PublicationOutcome = "APPROVED" | "REJECTED";

export interface PublicationRecord {
  id: string;
  public_identifier: string;
  title: string | null;
  public_summary: string | null;
  research_type: string | null;
  output_type: string | null;
  faculty: string | null;
  department: string | null;
  full_text_permitted: boolean;
  embargo: { scope: EmbargoScope; until: string | null };
  created_at: string;
}

export interface PublicationRequest {
  id: string;
  state: PublicationState;
  output: { id: string; title: string; output_type: string };
  research_work: {
    id: string;
    research_type: string;
    faculty: string;
    department: string;
  };
  requested_by: { id: string; display_name: string };
  requested_at: string;
  metadata_fields: MetadataField[];
  public_summary: string | null;
  rights_basis: string;
  eligibility: {
    eligible: boolean;
    work_status: string;
    reason: string;
  };
  file_intent: {
    full_text_permission: boolean;
    source_submission_version: {
      id: string;
      version_number: number;
      original_filename: string;
      media_type: string;
      sha256: string;
      scan_status: "CLEAN";
    } | null;
  };
  embargo: { scope: EmbargoScope; until: string | null };
  decision: {
    id: string;
    outcome: PublicationOutcome;
    rationale: string;
    decided_by: { id: string; display_name: string };
    decided_as_role: string;
    decided_at: string;
  } | null;
  publication_record: PublicationRecord | null;
}

export interface DecisionResult {
  request: PublicationRequest;
  decision: NonNullable<PublicationRequest["decision"]>;
  publication_record: PublicationRecord | null;
}

const API = "/api/v1";

export const publicationKeys = {
  all: ["publication-requests"] as const,
  queue: (state: "PENDING" | "DECIDED") =>
    ["publication-requests", state] as const,
  detail: (id: string) => ["publication-requests", id] as const,
  output: (id: string) => ["research-outputs", id] as const,
  submissions: (workId: string) =>
    ["publication-source-versions", workId] as const,
};

export function getOutput(outputId: string, signal?: AbortSignal) {
  return requestJson<ResearchOutput>(API + "/research-outputs/" + outputId, {
    signal,
  });
}

export function getSourceVersions(workId: string, signal?: AbortSignal) {
  return requestJson<SubmissionList>(
    API + "/research-works/" + workId + "/submissions",
    { signal },
  );
}

export function createPublicationRequest(
  token: string,
  outputId: string,
  idempotencyKey: string,
  body: {
    metadata_fields: MetadataField[];
    public_summary: string | null;
    rights_basis: string;
    full_text_permission: boolean;
    source_submission_version_id: string | null;
    embargo: { scope: EmbargoScope; until: string | null };
  },
) {
  return requestJson<PublicationRequest>(
    API + "/research-outputs/" + outputId + "/publication-requests",
    {
      method: "POST",
      headers: {
        "X-CSRF-Token": token,
        "Idempotency-Key": idempotencyKey,
      },
      body,
    },
  );
}

export function getPublicationQueue(
  state: "PENDING" | "DECIDED",
  signal?: AbortSignal,
) {
  return requestJson<{ items: PublicationRequest[] }>(
    API + "/publication-requests?state=" + state,
    { signal },
  );
}

export function getPublicationRequest(requestId: string, signal?: AbortSignal) {
  return requestJson<PublicationRequest>(
    API + "/publication-requests/" + requestId,
    { signal },
  );
}

export function decidePublication(
  token: string,
  requestId: string,
  idempotencyKey: string,
  body: { outcome: PublicationOutcome; rationale: string },
) {
  return requestJson<DecisionResult>(
    API + "/publication-requests/" + requestId + "/decisions",
    {
      method: "POST",
      headers: {
        "X-CSRF-Token": token,
        "Idempotency-Key": idempotencyKey,
      },
      body,
    },
  );
}
