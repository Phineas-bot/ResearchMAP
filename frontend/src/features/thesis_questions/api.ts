import { requestJson } from "../../api/client";

/** RM-119: an examiner's question about the version a review case examines. */
export type ThesisQuestionStatus =
  "queued" | "answered" | "not_found" | "declined" | "unavailable";

export interface ThesisQuestion {
  id: string;
  question: string;
  status: ThesisQuestionStatus;
  asked_at: string;
  completed_at: string | null;
  version_number: number;
  submission_version_id: string;
  /** Asked about an earlier version than the one this case examines. */
  out_of_date: boolean;
  /** Each statement cites passage numbers; none means unsupported. */
  statements: { statement: string; passages: number[] }[];
  passages: { n: number; page_number: number | null; excerpt: string }[];
  model: string | null;
}

export interface ThesisQuestions {
  version_number: number;
  items: ThesisQuestion[];
}

const path = (caseId: string) =>
  `/api/v1/submission-reviews/${caseId}/questions`;

export const thesisKeys = {
  questions: (caseId: string) => ["thesis-questions", caseId] as const,
};

export function getThesisQuestions(
  caseId: string,
  signal?: AbortSignal,
): Promise<ThesisQuestions> {
  return requestJson<ThesisQuestions>(path(caseId), { signal });
}

export function askThesis(
  csrfToken: string,
  caseId: string,
  question: string,
): Promise<ThesisQuestion> {
  return requestJson<ThesisQuestion>(path(caseId), {
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken },
    body: { question },
    acceptedStatuses: [202],
  });
}
