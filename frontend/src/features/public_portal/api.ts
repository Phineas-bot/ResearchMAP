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
  /** RM-097: one exact approved faculty or department name. */
  faculty: string;
  department: string;
  /** Only records published without a faculty (the homepage's other departments). */
  withoutFaculty?: boolean;
  page: number;
  /** The server's default (20) unless set, such as the homepage's six. */
  pageSize?: number;
}

export interface PublicCount {
  name: string;
  count: number;
}

/** Public records by approved faculty and department names (RM-097). */
export interface PublicOrganization {
  faculties: (PublicCount & { departments: PublicCount[] })[];
  /** Departments whose records were published without their faculty. */
  other_departments: PublicCount[];
}

const PUBLIC_API = "/api/v1/public";

export const publicKeys = {
  all: ["public-research"] as const,
  search: (search: PublicSearch) =>
    ["public-research", "search", search] as const,
  record: (identifier: string) =>
    ["public-research", "record", identifier] as const,
  areas: ["public-research", "areas"] as const,
  faculties: ["public-research", "faculties"] as const,
  guide: ["user-guide"] as const,
};

/** RM-118: the user guide, shared with the help assistant. Public, like /docs. */
export interface GuideSection {
  id: string;
  title: string;
  /** A small Markdown subset; `{mcp_endpoint}` stands for this site's MCP address. */
  markdown: string;
}

export interface Guide {
  version: string;
  title: string;
  lead: string;
  sections: GuideSection[];
}

export function getGuide(signal?: AbortSignal): Promise<Guide> {
  return requestJson<Guide>("/api/v1/guide", { signal });
}

export function searchPublicResearch(
  search: PublicSearch,
  signal?: AbortSignal,
) {
  const params = new URLSearchParams();
  if (search.query) params.set("q", search.query);
  if (search.author) params.set("author", search.author);
  if (search.area) params.set("area", search.area);
  if (search.faculty) params.set("faculty", search.faculty);
  if (search.department) params.set("department", search.department);
  if (search.withoutFaculty) params.set("without_faculty", "true");
  if (search.page > 1) params.set("page", String(search.page));
  if (search.pageSize) params.set("page_size", String(search.pageSize));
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

export function getPublicOrganization(signal?: AbortSignal) {
  return requestJson<PublicOrganization>(PUBLIC_API + "/faculties", {
    signal,
  });
}

/** The public search filtered to one approved value, as the homepage links to it. */
export function publicSearchUrl(filters: {
  q?: string;
  area?: string;
  faculty?: string;
  department?: string;
  without_faculty?: string;
}): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value) params.set(key, value);
  }
  const query = params.toString();
  return "/public/research" + (query ? "?" + query : "");
}

/** The download goes straight to the browser, so it is a plain link, not a fetch. */
export function fullTextUrl(identifier: string): string {
  return (
    PUBLIC_API + "/research/" + encodeURIComponent(identifier) + "/full-text"
  );
}
