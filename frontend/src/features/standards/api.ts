import { requestJson } from "../../api/client";

export type ResearchType =
  "BSC_PROJECT" | "MASTERS_THESIS" | "FACULTY_RESEARCH";
export type Rule =
  | {
      id: string;
      type: "REQUIRED_SECTION";
      severity: "INFO" | "WARNING" | "ERROR";
      title: string;
      section_title: string;
    }
  | {
      id: string;
      type: "MIN_REFERENCE_COUNT";
      severity: "INFO" | "WARNING" | "ERROR";
      title: string;
      minimum: number;
    }
  | {
      id: string;
      type: "MAX_PDF_PAGE_COUNT";
      severity: "INFO" | "WARNING" | "ERROR";
      title: string;
      maximum: number;
    };

export interface StandardVersion {
  id: string;
  profile_id: string;
  scope: {
    faculty_id: string;
    research_type: ResearchType;
    submission_requirement_code: string;
  };
  version: number;
  status: "DRAFT" | "VALIDATED";
  rules_schema_version: 1;
  rules: Rule[];
  validated_at: string | null;
}

const API = "/api/v1";
const headers = (token: string) => ({ "X-CSRF-Token": token });

export const standardKeys = {
  list: (facultyId: string) => ["standards", facultyId] as const,
};
export function getStandards(facultyId: string, signal?: AbortSignal) {
  return requestJson<{ items: StandardVersion[] }>(
    `${API}/standard-profiles?faculty_id=${facultyId}`,
    { signal },
  );
}
export function createStandard(
  token: string,
  body: {
    faculty_id: string;
    research_type: ResearchType;
    submission_requirement_code: string;
    rules_schema_version: 1;
    rules: Rule[];
  },
) {
  return requestJson<StandardVersion>(`${API}/standard-profiles`, {
    method: "POST",
    headers: headers(token),
    body,
  });
}
export function updateStandard(token: string, id: string, rules: Rule[]) {
  return requestJson<StandardVersion>(`${API}/standard-versions/${id}`, {
    method: "PATCH",
    headers: headers(token),
    body: { rules_schema_version: 1, rules },
  });
}
export function validateStandard(token: string, id: string) {
  return requestJson<StandardVersion>(
    `${API}/standard-versions/${id}/validate`,
    { method: "POST", headers: headers(token) },
  );
}
export function activateStandard(
  token: string,
  id: string,
  effectiveAt: string,
  rationale: string,
) {
  return requestJson(`${API}/standard-versions/${id}/activations`, {
    method: "POST",
    headers: headers(token),
    body: { effective_at: effectiveAt, rationale },
  });
}
export function createNextVersion(token: string, profileId: string) {
  return requestJson<StandardVersion>(
    `${API}/standard-profiles/${profileId}/versions`,
    { method: "POST", headers: headers(token) },
  );
}
