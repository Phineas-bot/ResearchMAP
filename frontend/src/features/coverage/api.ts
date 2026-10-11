import { requestJson } from "../../api/client";

export type CoverageDimension =
  | "recorded_year"
  | "semester"
  | "department"
  | "research_type"
  | "workflow_status"
  | "research_area"
  | "technology"
  | "publication_status";

export interface CoverageFilters {
  recorded_year: number | null;
  /** A semester id, or "none" for works without one (RM-105). */
  semester: string | null;
  department_id: string | null;
  research_type: string | null;
  workflow_status: string | null;
  research_area: string | null;
  technology: string | null;
  publication_status: string | null;
}

export interface CoverageBucket {
  key: string;
  label: string;
  count: number | null;
  suppression: "VISIBLE" | "PRIMARY" | "SECONDARY";
  drill_down_available: boolean;
}

export interface FilterOption {
  key: string;
  label: string;
}

export interface CoveragePageData {
  metric: {
    id: "research_work_count_v1";
    name: string;
    definition: string;
    source: "POSTGRESQL";
    missing_data: string;
  };
  suppression_policy: {
    id: "coverage-suppression-v1";
    minimum_group_size: number;
    primary_rule: string;
    secondary_rule: string;
  };
  visibility: "AUTHORIZED_GOVERNANCE_SCOPE_ONLY";
  dimension: CoverageDimension;
  applied_filters: CoverageFilters;
  population_total: number | null;
  buckets: CoverageBucket[];
  filter_options: Record<CoverageDimension, FilterOption[]>;
  as_of: string;
  interpretation: string;
}

export interface DrillDownPage {
  metric: CoveragePageData["metric"];
  visibility: "AUTHORIZED_GOVERNANCE_SCOPE_ONLY";
  dimension: CoverageDimension;
  bucket: CoverageBucket;
  applied_filters: CoverageFilters;
  total: number;
  items: Array<{
    research_work_id: string;
    title: string;
    research_type: string;
    status: string;
    department_id: string;
    department_name: string;
    recorded_year: number;
    research_work_url: string;
  }>;
  limit: number;
  offset: number;
  as_of: string;
}

export type CoverageRequest = {
  dimension: CoverageDimension;
} & Partial<Record<keyof CoverageFilters, string>>;

function parameters(request: CoverageRequest) {
  const query = new URLSearchParams({ dimension: request.dimension });
  for (const [key, value] of Object.entries(request)) {
    if (key !== "dimension" && value) query.set(key, value);
  }
  return query;
}

export const coverageKeys = {
  all: ["research-coverage"] as const,
  summary: (request: CoverageRequest) =>
    [...coverageKeys.all, "summary", request] as const,
  drillDown: (request: CoverageRequest, bucket: string) =>
    [...coverageKeys.all, "drill-down", request, bucket] as const,
};

export function getCoverage(request: CoverageRequest, signal?: AbortSignal) {
  return requestJson<CoveragePageData>(
    `/api/v1/analytics/coverage?${parameters(request)}`,
    { signal },
  );
}

export function getCoverageDrillDown(
  request: CoverageRequest,
  bucket: string,
  signal?: AbortSignal,
) {
  const query = parameters(request);
  query.set("bucket", bucket);
  return requestJson<DrillDownPage>(
    `/api/v1/analytics/coverage/drill-down?${query}`,
    { signal },
  );
}
