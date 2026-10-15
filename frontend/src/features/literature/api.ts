import { requestJson } from "../../api/client";

/** queued and running: the worker has not asked OpenAlex yet; failed: it couldn't. */
export type SearchStatus = "queued" | "running" | "completed" | "failed";

export type SearchFailure = "unavailable" | "rate_limited" | "rejected";

/** One published work, metadata only (policy 4.3): never an abstract. */
export interface LiteratureWork {
  rank: number;
  title: string;
  /** The first three authors; `author_count` is how many there are in all. */
  authors: string[];
  author_count: number;
  year: number | null;
  venue: string | null;
  cited_by_count: number;
  doi: string | null;
  /** Where the title links: the DOI, else the work's OpenAlex page. */
  url: string;
  open_access_url: string | null;
}

/** One search of one revision, run for its owner. */
export interface LiteratureSearch {
  id: string;
  version_id: string;
  version_number: number;
  status: SearchStatus;
  failure_kind: SearchFailure | null;
  /** Eight characters for support, when the search failed. */
  failure_reference: string | null;
  provider: { id: string; name: string; adapter_version: string };
  /** Exactly what was sent to the provider. */
  query: { title: string; keywords: string[]; text: string };
  requested_at: string;
  completed_at: string | null;
  /** How many works the provider found in all; `works` holds the most relevant ten. */
  total_results: number | null;
  works: LiteratureWork[];
}

export interface Literature {
  /** False when published-literature search is turned off on this site. */
  enabled: boolean;
  /** The proposal's current revision; a search of an older one is out of date. */
  reference_version_number: number;
  search: LiteratureSearch | null;
}

const API = "/api/v1";

export const literatureKeys = {
  all: ["published-literature"] as const,
  latest: (proposalId: string) => [...literatureKeys.all, proposalId] as const,
};

/** The owner's latest published-literature search of a proposal. */
export function getLiterature(
  proposalId: string,
  signal?: AbortSignal,
): Promise<Literature> {
  return requestJson<Literature>(`${API}/proposals/${proposalId}/literature`, {
    signal,
  });
}

/** Search for this revision's title and keywords, or get a recent identical search. */
export function findLiterature(
  csrfToken: string,
  versionId: string,
): Promise<Literature> {
  return requestJson<Literature>(
    `${API}/proposal-versions/${versionId}/literature-searches`,
    {
      method: "POST",
      headers: { "X-CSRF-Token": csrfToken },
      // 202 queues a new search; 200 returns a pending or recent one instead.
      acceptedStatuses: [200, 202],
    },
  );
}
