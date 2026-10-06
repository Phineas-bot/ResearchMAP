import { requestJson } from "../../api/client";
import type { Department, Faculty, Page } from "../identity/api";

/** Reference data the Research Administrator maintains (RM-095). */
const API = "/api/v1";

export type UnitStatus = "active" | "inactive";
export type TermKind = "research-areas" | "technologies";

export interface AcademicPeriod {
  id: string;
  code: string;
  name: string;
  starts_on: string;
  ends_on: string;
  status: UnitStatus;
}

export interface Term {
  id: string;
  code: string;
  name: string;
  active: boolean;
  created_at: string;
  verified_works: number;
}

export const referenceKeys = {
  all: ["reference-data"] as const,
  faculties: ["reference-data", "faculties"] as const,
  departments: ["reference-data", "departments"] as const,
  periods: ["reference-data", "academic-periods"] as const,
  terms: (kind: TermKind) => ["reference-data", "terms", kind] as const,
};

function writeHeaders(token: string): Record<string, string> {
  return { "X-CSRF-Token": token };
}

/** Every item of a paged list: the screen manages them all, however many there are. */
async function listAll<T>(path: string, signal?: AbortSignal): Promise<T[]> {
  const items: T[] = [];
  for (let page = 1; ; page += 1) {
    const result = await requestJson<Page<T>>(
      `${API}/${path}?page=${page}&page_size=100`,
      { signal },
    );
    items.push(...result.items);
    if (result.items.length === 0 || items.length >= result.total) return items;
  }
}

export function listFaculties(signal?: AbortSignal) {
  return listAll<Faculty>("faculties", signal);
}

export function listDepartments(signal?: AbortSignal) {
  return listAll<Department>("departments", signal);
}

export function listPeriods(signal?: AbortSignal) {
  return listAll<AcademicPeriod>("academic-periods", signal);
}

export function createFaculty(
  token: string,
  body: { code: string; name: string },
) {
  return requestJson<Faculty>(`${API}/admin/faculties`, {
    method: "POST",
    headers: writeHeaders(token),
    body,
  });
}

export function createDepartment(
  token: string,
  body: { code: string; name: string; faculty_id: string },
) {
  return requestJson<Department>(`${API}/admin/departments`, {
    method: "POST",
    headers: writeHeaders(token),
    body,
  });
}

export function createPeriod(
  token: string,
  body: { code: string; name: string; starts_on: string; ends_on: string },
) {
  return requestJson<AcademicPeriod>(`${API}/admin/academic-periods`, {
    method: "POST",
    headers: writeHeaders(token),
    body,
  });
}

export type UnitPath = "faculties" | "departments" | "academic-periods";

/** Rename or (de)activate a faculty, department or academic period. */
export function updateUnit(
  token: string,
  path: UnitPath,
  id: string,
  body: { name?: string; status?: UnitStatus },
) {
  return requestJson<Faculty | Department | AcademicPeriod>(
    `${API}/admin/${path}/${id}`,
    { method: "PATCH", headers: writeHeaders(token), body },
  );
}

export function listTerms(kind: TermKind, signal?: AbortSignal) {
  return requestJson<{ items: Term[] }>(`${API}/admin/taxonomy/${kind}`, {
    signal,
  });
}

export function createTerm(token: string, kind: TermKind, name: string) {
  return requestJson<Term>(`${API}/admin/taxonomy/${kind}`, {
    method: "POST",
    headers: writeHeaders(token),
    body: { name },
  });
}

export function updateTerm(
  token: string,
  kind: TermKind,
  id: string,
  body: { name?: string; active?: boolean },
) {
  return requestJson<Term>(`${API}/admin/taxonomy/${kind}/${id}`, {
    method: "PATCH",
    headers: writeHeaders(token),
    body,
  });
}
