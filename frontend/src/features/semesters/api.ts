import { requestJson } from "../../api/client";

/** Semesters inside each academic year (RM-105). */
const API = "/api/v1";

export type SemesterTerm = "FALL" | "SPRING" | "SUMMER";

export const SEMESTER_TERMS: Record<SemesterTerm, string> = {
  FALL: "Fall",
  SPRING: "Spring",
  SUMMER: "Summer",
};

export interface Semester {
  id: string;
  academic_period_id: string;
  academic_period_code: string;
  term: SemesterTerm;
  /** Like "Fall 2026": the term and the year it starts. */
  name: string;
  starts_on: string;
  ends_on: string;
  status: "active" | "inactive";
  /** A researcher may choose it for a new proposal: active and not yet ended. */
  selectable: boolean;
  /** The one a new proposal form pre-selects. */
  default: boolean;
}

/** How proposals, works and queue rows name their semester. */
export interface SemesterSummary {
  id: string;
  name: string;
  academic_period_code: string;
}

export const semesterKeys = {
  all: ["semesters"] as const,
  list: (selectable: boolean) => ["semesters", { selectable }] as const,
};

/** Semesters newest first; `selectable` keeps only those a new proposal may use. */
export function listSemesters(selectable: boolean, signal?: AbortSignal) {
  const query = selectable ? "?selectable=true" : "";
  return requestJson<{ items: Semester[] }>(`${API}/semesters${query}`, {
    signal,
  });
}

export function createSemester(
  token: string,
  body: {
    academic_period_id: string;
    term: SemesterTerm;
    starts_on: string;
    ends_on: string;
  },
) {
  return requestJson<Semester>(`${API}/admin/semesters`, {
    method: "POST",
    headers: { "X-CSRF-Token": token },
    body,
  });
}

export function updateSemester(
  token: string,
  id: string,
  body: Partial<Pick<Semester, "starts_on" | "ends_on" | "status">>,
) {
  return requestJson<Semester>(`${API}/admin/semesters/${id}`, {
    method: "PATCH",
    headers: { "X-CSRF-Token": token },
    body,
  });
}

/** "Fall 2026 · 2026-27", so a semester reads with its academic year. */
export function semesterLabel(
  semester: Pick<Semester, "name" | "academic_period_code">,
) {
  return `${semester.name} · ${semester.academic_period_code}`;
}
