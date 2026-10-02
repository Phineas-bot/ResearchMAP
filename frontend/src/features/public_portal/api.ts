import { requestJson } from "../../api/client";

/** RM-071: anonymous, read-only access to approved PublicationRecords. */

export interface PublicResearch {
  identifier: string;
  title: string | null;
  public_summary: string | null;
  research_type: string | null;
  output_type: string | null;
  faculty: string | null;
  department: string | null;
  authors: string[];
  research_areas: string[];
  published_on: string;
  full_text: {
    available: boolean;
    media_type: string | null;
    available_from: string | null;
  };
}

export interface PublicResearchPage {
  items: PublicResearch[];
  total: number;
  page: number;
  page_size: number;
}

export interface PublicSearch {
  query: string;
  author: string;
  area: string;
  page: number;
}

const PUBLIC_API = "/api/v1/public";

export const publicKeys = {
  all: ["public-research"] as const,
  search: (search: PublicSearch) =>
    ["public-research", "search", search] as const,
  record: (identifier: string) =>
    ["public-research", "record", identifier] as const,
  areas: ["public-research", "areas"] as const,
};

export function searchPublicResearch(
  search: PublicSearch,
  signal?: AbortSignal,
) {
  const params = new URLSearchParams();
  if (search.query) params.set("q", search.query);
  if (search.author) params.set("author", search.author);
  if (search.area) params.set("area", search.area);
  if (search.page > 1) params.set("page", String(search.page));
  const query = params.toString();
  return requestJson<PublicResearchPage>(
    PUBLIC_API + "/research" + (query ? "?" + query : ""),
    { signal },
  );
}

export function getPublicResearch(identifier: string, signal?: AbortSignal) {
  return requestJson<PublicResearch>(
    PUBLIC_API + "/research/" + encodeURIComponent(identifier),
    { signal },
  );
}

export function getPublicAreas(signal?: AbortSignal) {
  return requestJson<{ items: { name: string; count: number }[] }>(
    PUBLIC_API + "/research-areas",
    { signal },
  );
}

/** The download goes straight to the browser, so it is a plain link, not a fetch. */
export function fullTextUrl(identifier: string): string {
  return (
    PUBLIC_API + "/research/" + encodeURIComponent(identifier) + "/full-text"
  );
}
