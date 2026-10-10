import { requestJson } from "../../api/client";

/**
 * What a ResearchWork is about, proposed by its researchers (RM-096). Technologies are
 * verified when proposed; the assigned supervisor decides research areas (RM-101).
 */
const API = "/api/v1";

export type ClassificationKind = "research-areas" | "technologies";
export type ClassificationState = "UNVERIFIED" | "VERIFIED" | "REJECTED";
export type ClassificationDecision = "VERIFY" | "REJECT";

export interface Person {
  id: string;
  display_name: string;
}

export interface ClassificationEntry {
  id: string;
  kind: ClassificationKind;
  term: { id: string; code: string; name: string; active: boolean };
  state: ClassificationState;
  source_type: string;
  proposed_by: Person | null;
  proposed_at: string;
  decided_by: Person | null;
  decided_at: string | null;
  note: string | null;
}

export interface TermOption {
  id: string;
  name: string;
}

export interface WorkClassifications {
  research_work_id: string;
  research_areas: ClassificationEntry[];
  technologies: ClassificationEntry[];
  can_propose: boolean;
  /** Whether the viewer may verify or reject research areas. */
  can_decide: boolean;
  /** No supervisor is assigned yet, so research areas wait for one. */
  awaiting_supervisor: boolean;
  /** Active terms the viewer may propose; empty unless they may propose. */
  options: { research_areas: TermOption[]; technologies: TermOption[] };
}

export const classificationKeys = {
  work: (workId: string) =>
    ["research-works", workId, "classifications"] as const,
};

function writeHeaders(token: string): Record<string, string> {
  return { "X-CSRF-Token": token };
}

export function getClassifications(workId: string, signal?: AbortSignal) {
  return requestJson<WorkClassifications>(
    `${API}/research-works/${workId}/classifications`,
    { signal },
  );
}

export function proposeClassification(
  token: string,
  workId: string,
  body: { kind: ClassificationKind; term_id: string },
) {
  return requestJson<ClassificationEntry>(
    `${API}/research-works/${workId}/classifications`,
    { method: "POST", headers: writeHeaders(token), body },
  );
}

export function withdrawClassification(
  token: string,
  workId: string,
  entry: ClassificationEntry,
) {
  return requestJson<undefined>(
    `${API}/research-works/${workId}/classifications/${entry.kind}/${entry.id}`,
    { method: "DELETE", headers: writeHeaders(token) },
  );
}

export function decideClassification(
  token: string,
  workId: string,
  entry: ClassificationEntry,
  body: { decision: ClassificationDecision; note: string | null },
) {
  return requestJson<ClassificationEntry>(
    `${API}/research-works/${workId}/classifications/${entry.kind}/${entry.id}/decision`,
    { method: "POST", headers: writeHeaders(token), body },
  );
}
