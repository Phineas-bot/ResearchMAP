import { requestJson } from "../../api/client";
import type { RangeRuleType, RuleType, Severity } from "../compliance/api";

export type ResearchType =
  "BSC_PROJECT" | "MASTERS_THESIS" | "FACULTY_RESEARCH";

interface RuleBase {
  id: string;
  severity: Severity;
  title: string;
}
/** A count's limits (RM-107); its severity follows from the limit crossed. */
export interface RangeRule {
  id: string;
  type: RangeRuleType;
  title: string;
  minimum?: number;
  maximum?: number;
}
export type Rule =
  | (RuleBase & {
      type: "REQUIRED_SECTION";
      section_title: string;
      alternatives?: string[];
    })
  | (RuleBase & { type: "MIN_REFERENCE_COUNT"; minimum: number })
  | (RuleBase & { type: "MAX_PDF_PAGE_COUNT"; maximum: number })
  | RangeRule;

export interface Activation {
  id: string;
  effective_at: string;
  rationale: string;
  activated_at: string;
}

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
  created_at: string;
  updated_at: string;
  validated_at: string | null;
  activation: Activation | null;
}

export type { RangeRuleType, RuleType, Severity };

const API = "/api/v1";
const headers = (token: string) => ({ "X-CSRF-Token": token });

export const standardKeys = {
  list: (facultyId: string) => ["standards", facultyId] as const,
};

export function getStandards(facultyId: string, signal?: AbortSignal) {
  return requestJson<{ items: StandardVersion[] }>(
    `${API}/standard-profiles?faculty_id=${encodeURIComponent(facultyId)}`,
    { signal },
  );
}

export function createStandard(
  token: string,
  body: {
    faculty_id: string;
    research_type: ResearchType;
    submission_requirement_code: string;
    rules: Rule[];
  },
) {
  return requestJson<StandardVersion>(`${API}/standard-profiles`, {
    method: "POST",
    headers: headers(token),
    body: { ...body, rules_schema_version: 1 },
  });
}

export function updateStandard(
  token: string,
  versionId: string,
  rules: Rule[],
) {
  return requestJson<StandardVersion>(`${API}/standard-versions/${versionId}`, {
    method: "PATCH",
    headers: headers(token),
    body: { rules_schema_version: 1, rules },
  });
}

export function validateStandard(token: string, versionId: string) {
  return requestJson<StandardVersion>(
    `${API}/standard-versions/${versionId}/validate`,
    { method: "POST", headers: headers(token) },
  );
}

export function activateStandard(
  token: string,
  versionId: string,
  body: { effective_at: string; rationale: string },
) {
  return requestJson<Activation>(
    `${API}/standard-versions/${versionId}/activations`,
    { method: "POST", headers: headers(token), body },
  );
}

export function createNextVersion(token: string, profileId: string) {
  return requestJson<StandardVersion>(
    `${API}/standard-profiles/${profileId}/versions`,
    { method: "POST", headers: headers(token) },
  );
}
