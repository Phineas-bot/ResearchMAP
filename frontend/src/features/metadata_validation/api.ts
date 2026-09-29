import { requestJson } from "../../api/client";

export type MetadataField = "TITLE" | "ABSTRACT" | "KEYWORDS";
export type DecisionKind = "ACCEPT" | "CORRECT" | "REJECT";
export type CandidateStatus =
  "PENDING" | "ACCEPTED" | "CORRECTED" | "REJECTED" | "SUPERSEDED";

export interface Person {
  id: string;
  display_name: string;
}

export interface MetadataDecision {
  id: string;
  decision: DecisionKind;
  corrected_value: string | null;
  corrected_keywords: string[] | null;
  rationale: string | null;
  decided_by: Person;
  /** The role the person was acting in. */
  decided_as: string | null;
  decided_at: string;
}

/** An extracted suggestion. Its text is plain text: never render it as markup. */
export interface MetadataCandidate {
  id: string;
  field: MetadataField;
  outcome: "FOUND" | "NOT_FOUND";
  confidence: "LABELED" | "POSITIONAL" | "NOT_APPLICABLE";
  extracted_value: string | null;
  normalized_keywords: string[] | null;
  source: {
    submission_version_id: string;
    version_number: number;
    processing_run_id: string;
    /** A PDF page; null for a DOCX, whose offsets count through the whole document. */
    page_number: number | null;
    start_offset: number | null;
    end_offset: number | null;
  };
  extractor: { name: string; version: string };
  created_at: string;
  /** The source version is submitted, so the candidate can be decided. */
  submitted: boolean;
  status: CandidateStatus;
  can_decide: boolean;
  decision: MetadataDecision | null;
  superseded_by: string | null;
  superseded_at: string | null;
}

export interface ValidatedValue {
  field: MetadataField;
  revision: number;
  value: string | null;
  keywords: string[] | null;
  source_candidate_id: string;
  decision_id: string;
  validated_by: Person;
  validated_at: string;
}

export interface SubmissionMetadata {
  submission_id: string;
  requirement: { code: string; label: string };
  validated_document_title: ValidatedValue | null;
  validated_abstract: ValidatedValue | null;
  validated_keywords: ValidatedValue | null;
  /** Every validated revision, newest first. */
  history: ValidatedValue[];
  /** Newest version first, then title, abstract and keywords. */
  candidates: MetadataCandidate[];
}

export interface WorkMetadata {
  research_work_id: string;
  /** The title the work was registered with; validation never changes it. */
  registered_title: string;
  can_validate: boolean;
  submissions: SubmissionMetadata[];
}

export interface DecisionResult {
  candidate_id: string;
  decision: MetadataDecision;
  validated: ValidatedValue | null;
}

const API = "/api/v1";

export const metadataKeys = {
  work: (id: string) => ["research-works", id, "metadata"] as const,
};

export function getWorkMetadata(
  id: string,
  signal?: AbortSignal,
): Promise<WorkMetadata> {
  return requestJson<WorkMetadata>(`${API}/research-works/${id}/metadata`, {
    signal,
  });
}

/** Accept, correct or reject one candidate; a retry with the same key returns it. */
export function decideCandidate(
  csrfToken: string,
  candidateId: string,
  request: {
    decision: DecisionKind;
    correctedValue: string | null;
    correctedKeywords: string[] | null;
    rationale: string;
    idempotencyKey: string;
  },
): Promise<DecisionResult> {
  return requestJson<DecisionResult>(
    `${API}/metadata-candidates/${candidateId}/decisions`,
    {
      method: "POST",
      headers: {
        "X-CSRF-Token": csrfToken,
        "Idempotency-Key": request.idempotencyKey,
      },
      body: {
        decision: request.decision,
        corrected_value: request.correctedValue,
        corrected_keywords: request.correctedKeywords,
        rationale: request.rationale.trim() === "" ? null : request.rationale,
      },
      acceptedStatuses: [200, 201],
    },
  );
}
