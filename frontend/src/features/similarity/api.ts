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
  matches: SimilarityMatch[];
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
