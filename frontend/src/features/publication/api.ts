import { requestJson } from "../../api/client";
import type { ResearchType } from "../proposals/api";
import {
  filterKey,
  filterParams,
  type ResearchFilter,
} from "../semesters/filters";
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
  authors: string[];
  research_areas: string[];
  full_text_permitted: boolean;
  embargo: { scope: EmbargoScope; until: string | null };
  embargo_released_at: string | null;
  withdrawal: {
    id: string;
    rationale: string;
    withdrawn_by: { id: string; display_name: string };
    withdrawn_as_role: string;
    withdrawn_at: string;
  } | null;
  created_at: string;
}

export interface PublicationOptions {
  authors: {
    id: string;
    display_name: string;
    contribution_role: "lead" | "co_researcher";
  }[];
  research_areas: { id: string; name: string }[];
}

export interface PublicationRequest {
  id: string;
  state: PublicationState;
  output: { id: string; title: string; output_type: string };
  research_work: {
    id: string;
    research_type: ResearchType;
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
  authors: { id: string; display_name: string }[];
  research_areas: { id: string; name: string }[];
}

export interface DecisionResult {
  request: PublicationRequest;
  decision: NonNullable<PublicationRequest["decision"]>;
  publication_record: PublicationRecord | null;
}

const API = "/api/v1";

export const publicationKeys = {
  all: ["publication-requests"] as const,
  queue: (state: "PENDING" | "DECIDED", filter: ResearchFilter) =>
    ["publication-requests", state, ...filterKey(filter)] as const,
  detail: (id: string) => ["publication-requests", id] as const,
  output: (id: string) => ["research-outputs", id] as const,
  options: (id: string) => ["publication-options", id] as const,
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
    author_user_ids: string[];
    research_area_ids: string[];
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
  filter: ResearchFilter,
  signal?: AbortSignal,
) {
  const query = new URLSearchParams([
    ["state", state],
    ...filterParams(filter),
  ]);
  return requestJson<{ items: PublicationRequest[] }>(
    API + "/publication-requests?" + query.toString(),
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

export function getPublicationOptions(outputId: string, signal?: AbortSignal) {
  return requestJson<PublicationOptions>(
    API + "/research-outputs/" + outputId + "/publication-options",
    { signal },
  );
}

export function withdrawPublication(
  token: string,
  recordId: string,
  idempotencyKey: string,
  body: { rationale: string },
) {
  return requestJson<{ publication_record: PublicationRecord }>(
    API + "/publication-records/" + recordId + "/withdrawals",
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
