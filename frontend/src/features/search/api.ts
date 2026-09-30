import { requestJson } from "../../api/client";

export type SearchMode = "HYBRID" | "KEYWORD_ONLY";
export type IndexState = "READY" | "STALE" | "UNAVAILABLE";

export interface SearchFacet {
  value: string;
  label: string;
  count: number;
}

export interface SearchResult {
  research_work_id: string;
  submission_version_id: string;
  title: string;
  abstract: string;
  keywords: string[];
  research_type: string;
  status: string;
  department_id: string;
  department_name: string;
  submitted_at: string;
  score: number;
  keyword_score: number;
  semantic_similarity: number | null;
  matched_fields: string[];
  snippet: string;
  research_work_url: string;
}

export interface SearchPage {
  query: string;
  mode: SearchMode;
  index_state: IndexState;
  degraded_reason: string | null;
  configuration_version: string;
  model: {
    name: string;
    revision: string;
    weights_sha256: string;
    dimensions: number;
    preprocessing_version: string;
  } | null;
  visibility: "AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY";
  total: number;
  research_type_facets: SearchFacet[];
  department_facets: SearchFacet[];
  items: SearchResult[];
  next_cursor: string | null;
}

export interface SearchRequest {
  query: string;
  researchTypes: string[];
  departmentIds: string[];
}

export const searchKeys = {
  all: ["research-search"] as const,
  query: (request: SearchRequest) => [...searchKeys.all, request] as const,
};

export function searchResearch(
  request: SearchRequest,
  cursor: string | undefined,
  signal?: AbortSignal,
): Promise<SearchPage> {
  const query = new URLSearchParams({ q: request.query, limit: "10" });
  for (const value of request.researchTypes)
    query.append("research_type", value);
  for (const value of request.departmentIds)
    query.append("department_id", value);
  if (cursor) query.set("cursor", cursor);
  return requestJson<SearchPage>(`/api/v1/research-search?${query}`, {
    signal,
  });
}
