import { requestJson } from "../../api/client";
import type { ProposalStatus, ResearchType } from "../proposals/api";

/** queued and running: the worker has not finished; failed: it gave up. */
export type CheckState = "queued" | "running" | "completed" | "failed";

export interface CheckProvenance {
  model: {
    name: string;
    revision: string;
    weights_sha256: string;
    dimensions: number;
  };
  preprocessing_version: string;
  ranking_version: string;
  corpus: {
    definition: string;
    /** How many revisions were compared. All of them are ones the reader may open. */
    size: number;
    digest: string;
    department_name: string | null;
  };
  started_at: string;
}

/**
 * One related-work check of one exact revision. Owners see their own checks;
 * Department Coordinators see their department's checks. Neither sees the other's.
 */
export interface CheckSummary {
  id: string;
  proposal_id: string;
  version_id: string;
  version_number: number;
  scope: "owner" | "department";
  origin: "request" | "submission";
  state: CheckState;
  /** A newer revision exists, or the check used a model that has since changed. */
  out_of_date: boolean;
  /** The revision the reader works from: current for owners, submitted for coordinators. */
  reference_version_number: number;
  requested_at: string;
  requested_by: { id: string; display_name: string } | null;
  completed_at: string | null;
  failure_reference: string | null;
  provenance: CheckProvenance | null;
}

export interface EvidenceGroup {
  /** Closeness of meaning from 0 to 1; null when either text is missing. */
  similarity: number | null;
  shared_terms: string[];
}

export interface CheckMatch {
  ordinal: number;
  proposal_id: string;
  version_id: string;
  version_number: number;
  title: string;
  /** The other researcher's name for coordinators; null for the reader's own proposals. */
  researcher_name: string | null;
  research_type: ResearchType;
  same_research_type: boolean;
  status: ProposalStatus;
  submitted_at: string | null;
  saved_at: string;
  excerpt: string;
  topic: EvidenceGroup;
  method: EvidenceGroup;
  shared_keywords: string[];
  score: number;
}

export interface CheckReport extends CheckSummary {
  matches: CheckMatch[];
  earlier_runs: CheckSummary[];
}

export interface LatestChecks {
  items: { proposal_id: string; latest: CheckSummary | null }[];
}

const API = "/api/v1";

export const checkKeys = {
  all: ["related-work"] as const,
  latest: (proposalIds: readonly string[]) =>
    [...checkKeys.all, "latest", ...proposalIds] as const,
  report: (versionId: string) =>
    [...checkKeys.all, "report", versionId] as const,
};

/** The API answers for at most this many proposals per request. */
const MAX_PROPOSALS_PER_REQUEST = 50;

/** The latest check of each proposal in the caller's scope. */
export async function getLatestChecks(
  proposalIds: readonly string[],
  signal?: AbortSignal,
): Promise<LatestChecks> {
  const batches: string[][] = [];
  for (
    let start = 0;
    start < proposalIds.length;
    start += MAX_PROPOSALS_PER_REQUEST
  ) {
    batches.push(proposalIds.slice(start, start + MAX_PROPOSALS_PER_REQUEST));
  }
  const pages = await Promise.all(
    batches.map((batch) =>
      requestJson<LatestChecks>(
        `${API}/proposal-analyses?${new URLSearchParams(batch.map((id) => ["proposal_id", id]))}`,
        { signal },
      ),
    ),
  );
  return { items: pages.flatMap((page) => page.items) };
}

/** The latest check of a revision in the caller's scope, with its evidence. */
export function getCheckReport(
  versionId: string,
  signal?: AbortSignal,
): Promise<CheckReport> {
  return requestJson<CheckReport>(
    `${API}/proposal-versions/${versionId}/analysis`,
    { signal },
  );
}

/** Queue a check of this revision, or get the one still pending. */
export function startCheck(
  csrfToken: string,
  versionId: string,
): Promise<CheckSummary> {
  return requestJson<CheckSummary>(
    `${API}/proposal-versions/${versionId}/analyses`,
    {
      method: "POST",
      headers: { "X-CSRF-Token": csrfToken },
      // 202 queues a new check; 200 returns the one already pending.
      acceptedStatuses: [200, 202],
    },
  );
}
