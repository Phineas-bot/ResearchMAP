import { requestJson } from "../../api/client";
import type { ResearchType } from "../proposals/api";
import {
  filterKey,
  filterParams,
  type ResearchFilter,
} from "../semesters/filters";

export type ReviewOutcome = "APPROVE" | "REQUEST_CORRECTIONS" | "ESCALATE";
export type ReviewStatus = "OPEN" | "ESCALATED" | "DECIDED";
export type EvidenceStatus = "PENDING" | "AVAILABLE" | "UNAVAILABLE";

export interface ReviewSummary {
  id: string;
  status: ReviewStatus;
  research_work: {
    id: string;
    title: string;
    research_type: ResearchType;
    /** RM-105: null for imported works and works from before semesters. */
    semester_id: string | null;
  };
  workflow: {
    instance_id: string;
    revision: number;
    stage: string;
    responsible_role: string;
  };
  source_version: {
    id: string;
    submission_id: string;
    version_number: number;
    filename: string;
    media_type: string;
    size_bytes: number;
    sha256: string;
    submitted_at: string;
    file_url: string;
    /** Opens the file in the browser; only PDF versions have one (RM-103). */
    view_url: string | null;
  };
  can_decide: boolean;
  created_at: string;
}

interface EvidencePanel {
  status: EvidenceStatus;
  reason: string | null;
  run_id?: string | null;
  run_status?: string | null;
  standard_version_id?: string | null;
  findings?: Array<{
    ordinal: number;
    rule_id: string;
    title: string;
    severity: string;
    outcome: "PASS" | "FAIL" | "NOT_EVALUATED";
    advisory_evidence: boolean;
  }> | null;
}

export interface SimilarityEvidencePanel {
  status: EvidenceStatus;
  reason: string | null;
  report_id: string | null;
  run_status: "QUEUED" | "PROCESSING" | "COMPLETE" | "FAILED" | null;
  corpus_version_id: string | null;
  corpus_definition: string | null;
  corpus_digest: string | null;
  algorithm_version: string | null;
  configuration_digest: string | null;
  exclusions: Record<string, unknown>;
  matches: Array<{
    ordinal: number;
    score: number;
    target_chunk_id: string;
    source_chunk_id: string;
    source_submission_version_id: string;
    target_coordinates: Record<string, unknown>;
    source_coordinates: Record<string, unknown>;
    target_excerpt: string;
    source_excerpt: string;
    target_file_url: string;
    source_file_url: string;
  }>;
}

export interface ReviewDecision {
  id: string;
  review_case_id: string;
  sequence: number;
  outcome: ReviewOutcome;
  rationale: string;
  actor_user_id: string;
  actor_role: string;
  source_version_id: string;
  workflow_transition: string | null;
  workflow_revision_before: number;
  workflow_revision_after: number | null;
  evidence_snapshot: Record<string, unknown>;
  decided_at: string;
}

export interface ReviewDetail extends ReviewSummary {
  evidence: {
    compliance: EvidencePanel;
    similarity: SimilarityEvidencePanel;
    ai_risk: EvidencePanel;
  };
  decisions: ReviewDecision[];
  allowed_outcomes: ReviewOutcome[];
}

const API = "/api/v1";

export const reviewKeys = {
  all: ["submission-reviews"] as const,
  list: (filter: ResearchFilter) =>
    ["submission-reviews", "list", ...filterKey(filter)] as const,
  detail: (id: string) => ["submission-reviews", id] as const,
};

export function getReviews(filter: ResearchFilter, signal?: AbortSignal) {
  const query = new URLSearchParams(filterParams(filter));
  return requestJson<{ items: ReviewSummary[] }>(
    `${API}/submission-reviews${query.size ? `?${query}` : ""}`,
    { signal },
  );
}

export function getReview(id: string, signal?: AbortSignal) {
  return requestJson<ReviewDetail>(`${API}/submission-reviews/${id}`, {
    signal,
  });
}

export function recordReviewDecision(
  token: string,
  id: string,
  idempotencyKey: string,
  body: {
    outcome: ReviewOutcome;
    rationale: string;
    workflow_revision: number;
  },
) {
  return requestJson<ReviewDecision>(
    `${API}/submission-reviews/${id}/decisions`,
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
