import { requestJson } from "../../api/client";

export type SimilarityStatus = "QUEUED" | "PROCESSING" | "COMPLETE" | "FAILED";

export interface SimilarityCoordinates {
  source_kind: "pdf_page" | "docx_character";
  page_number: number | null;
  start_offset: number;
  end_offset: number;
  chunk_ordinal: number;
}

export interface SimilarityMatch {
  ordinal: number;
  score: number;
  target_chunk_id: string;
  source_chunk_id: string;
  source_submission_version_id: string;
  target_coordinates: SimilarityCoordinates;
  source_coordinates: SimilarityCoordinates;
  target_excerpt: string;
  source_excerpt: string;
  target_file_url: string;
  source_file_url: string;
}

/** RM-106: how a pair is similar, from evaluated thresholds (ADR-018). */
export type SimilarityLabel = "verbatim" | "paraphrase" | "related_topic";

export interface PieceLocation {
  page_number: number | null;
  start_offset: number;
  end_offset: number;
}

export interface SimilarityExplanation {
  status: "COMPLETE" | "UNAVAILABLE";
  text: string | null;
  citations: string[];
  unavailable_reason: string | null;
  provider: string | null;
  model: string | null;
  policy_version: string | null;
  egress: string | null;
  created_at: string;
  advisory: "AI_EXPLANATION_ADVISORY_ONLY";
}

export interface SimilarityPair {
  ordinal: number;
  label: SimilarityLabel;
  word_overlap: number;
  cosine: number;
  confirmation_score: number | null;
  entailment_score: number | null;
  target_language: string;
  source_language: string;
  target_text: string;
  source_text: string;
  target_location: PieceLocation;
  source_location: PieceLocation;
  source_submission_version_id: string;
  target_file_url: string;
  source_file_url: string;
  explanation: SimilarityExplanation | null;
}

export interface SimilaritySource {
  research_work_id: string;
  title: string;
  research_type: string;
  same_research_work: boolean;
  strongest_label: SimilarityLabel;
  coverage: number;
  pair_count: number;
  pairs: SimilarityPair[];
}

/** Paraphrase similarity v2; earlier reports used chunk similarity. */
export const PARAPHRASE_ALGORITHM = "submission-paraphrase-v2";

export interface SimilarityReport {
  id: string;
  submission_version_id: string;
  processing_run_id: string;
  corpus: {
    id: string;
    definition: string;
    digest: string;
    exclusions: Record<string, unknown>;
    created_at: string;
  };
  index_version_id: string | null;
  rerun_of_report_id: string | null;
  status: SimilarityStatus;
  algorithm_version: string;
  configuration: Record<string, unknown>;
  configuration_digest: string;
  input_digest: string;
  failure: { code: string; message: string; retryable: boolean } | null;
  queued_at: string;
  started_at: string | null;
  completed_at: string | null;
  runtime_ms: number | null;
  /** v1 chunk matches; empty for v2 reports. */
  matches: SimilarityMatch[];
  /** v2: computed from the sources this viewer may see. */
  coverage?: number | null;
  coverage_by_label?: { verbatim: number; paraphrase: number } | null;
  compared_characters?: number | null;
  sources?: SimilaritySource[];
  stage_timings?: Record<string, number> | null;
  can_rerun: boolean;
}

export interface SimilarityReportList {
  submission_version_id: string;
  advisory: "HUMAN_REVIEW_EVIDENCE_NOT_MISCONDUCT_DECISION";
  items: SimilarityReport[];
}

const API = "/api/v1";

export const similarityKeys = {
  reports: (versionId: string) => ["similarity-reports", versionId] as const,
};

export function getSimilarityReports(versionId: string, signal?: AbortSignal) {
  return requestJson<SimilarityReportList>(
    `${API}/submission-versions/${versionId}/similarity-reports`,
    { signal },
  );
}

export function requestSimilarityRerun(
  token: string,
  versionId: string,
  idempotencyKey: string,
) {
  return requestJson<SimilarityReport>(
    `${API}/submission-versions/${versionId}/similarity-runs`,
    {
      method: "POST",
      headers: {
        "X-CSRF-Token": token,
        "Idempotency-Key": idempotencyKey,
      },
      acceptedStatuses: [200, 202],
    },
  );
}
