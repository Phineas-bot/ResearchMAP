import { requestJson } from "../../api/client";
import type { SemesterSummary } from "../semesters/api";
import {
  filterKey,
  filterParams,
  NO_FILTER,
  type ResearchFilter,
} from "../semesters/filters";

export type ResearchType =
  "BSC_PROJECT" | "MASTERS_THESIS" | "FACULTY_RESEARCH";

export const RESEARCH_TYPE_LABELS: Record<ResearchType, string> = {
  BSC_PROJECT: "BSc project",
  MASTERS_THESIS: "Master's thesis",
  FACULTY_RESEARCH: "Faculty research",
};

export interface RevisionContent {
  title: string;
  abstract: string;
  keywords: string[];
  methodology_summary: string;
}

export interface Revision extends RevisionContent {
  id: string;
  proposal_id: string;
  version_number: number;
  created_by: string;
  created_at: string;
}

export type ProposalStatus =
  "draft" | "submitted" | "revision_requested" | "approved" | "rejected";

/**
 * A proposal as the caller may see it. Owners see their working state; Department
 * Coordinators see the submitted revision's title, number and time.
 */
export interface ProposalSummary {
  id: string;
  title: string;
  research_type: ResearchType;
  status: ProposalStatus;
  department: { id: string; code: string; name: string };
  owner: { id: string; display_name: string };
  current_version_number: number;
  created_at: string;
  updated_at: string;
  submitted_at: string | null;
  submitted_version_number: number | null;
  /** When an approval or rejection ended the proposal. */
  decided_at: string | null;
  /** When the work is carried out (RM-105); null for proposals from before semesters. */
  semester: SemesterSummary | null;
}

/** The ResearchWork an approval created, from the approved revision. */
export interface ResearchWorkSummary {
  id: string;
  title: string;
  status: string;
  proposal_version_id: string;
  created_at: string;
}

export interface ProposalDetail extends ProposalSummary {
  research_work: ResearchWorkSummary | null;
  current_revision: Revision;
  revisions: {
    id: string;
    version_number: number;
    title: string;
    created_at: string;
  }[];
}

export interface ProposalPage {
  items: ProposalSummary[];
  page: number;
  page_size: number;
  total: number;
}

const API = "/api/v1";

export const proposalKeys = {
  all: ["proposals"] as const,
  list: (
    statuses: readonly ProposalStatus[] = [],
    filter: ResearchFilter = NO_FILTER,
  ) =>
    [...proposalKeys.all, "list", ...statuses, ...filterKey(filter)] as const,
  detail: (id: string) => [...proposalKeys.all, "detail", id] as const,
  revision: (id: string) => [...proposalKeys.all, "revision", id] as const,
};

/** Coordinators get the review queue by default; `statuses` picks other states. */
export function listProposals(
  signal?: AbortSignal,
  statuses: readonly ProposalStatus[] = [],
  filter: ResearchFilter = NO_FILTER,
): Promise<ProposalPage> {
  const query = new URLSearchParams([
    ["page_size", "100"],
    ...filterParams(filter),
  ]);
  for (const status of statuses) query.append("status", status);
  return requestJson<ProposalPage>(`${API}/proposals?${query}`, { signal });
}

export function getProposal(
  id: string,
  signal?: AbortSignal,
): Promise<ProposalDetail> {
  return requestJson<ProposalDetail>(`${API}/proposals/${id}`, { signal });
}

export function getRevision(
  id: string,
  signal?: AbortSignal,
): Promise<Revision> {
  return requestJson<Revision>(`${API}/proposal-versions/${id}`, { signal });
}

export function createProposal(
  csrfToken: string,
  input: RevisionContent & { research_type: ResearchType; semester_id: string },
): Promise<ProposalDetail> {
  return requestJson<ProposalDetail>(`${API}/proposals`, {
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken },
    body: input,
  });
}

/** Move an editable proposal to another current or upcoming semester (RM-105). */
export function changeSemester(
  csrfToken: string,
  proposalId: string,
  semesterId: string,
): Promise<ProposalDetail> {
  return requestJson<ProposalDetail>(
    `${API}/proposals/${proposalId}/semester`,
    {
      method: "PUT",
      headers: { "X-CSRF-Token": csrfToken },
      body: { semester_id: semesterId },
    },
  );
}

export function saveRevision(
  csrfToken: string,
  proposalId: string,
  input: RevisionContent & { base_version_number: number },
): Promise<ProposalDetail> {
  return requestJson<ProposalDetail>(
    `${API}/proposals/${proposalId}/versions`,
    {
      method: "POST",
      headers: { "X-CSRF-Token": csrfToken },
      body: input,
    },
  );
}

/** Submit the current revision for review. It is frozen afterwards. */
export function submitProposal(
  csrfToken: string,
  proposalId: string,
  baseVersionNumber: number,
): Promise<ProposalDetail> {
  return requestJson<ProposalDetail>(`${API}/proposals/${proposalId}/submit`, {
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken },
    body: { base_version_number: baseVersionNumber },
  });
}

export type DecisionOutcome = "approve" | "request_revision" | "reject";

/** A Department Coordinator's decision on one exact submitted revision. */
export interface ProposalDecision {
  id: string;
  proposal_id: string;
  version_id: string;
  version_number: number;
  decision: DecisionOutcome;
  rationale: string | null;
  decided_by: { id: string; display_name: string };
  decided_by_role: string;
  previous_status: string;
  next_status: string;
  policy_version: string;
  decided_at: string;
  research_work: ResearchWorkSummary | null;
}

export const decisionKeys = {
  all: ["decisions"] as const,
  proposal: (id: string) => [...decisionKeys.all, id] as const,
};

/** Every decision on a proposal, newest first. */
export async function getDecisions(
  proposalId: string,
  signal?: AbortSignal,
): Promise<ProposalDecision[]> {
  const page = await requestJson<{ items: ProposalDecision[] }>(
    `${API}/proposals/${proposalId}/decisions`,
    { signal },
  );
  return page.items;
}

/** Record a decision; an identical retry returns the recorded one. */
export function recordDecision(
  csrfToken: string,
  versionId: string,
  decision: DecisionOutcome,
  rationale: string,
): Promise<ProposalDecision> {
  return requestJson<ProposalDecision>(
    `${API}/proposal-versions/${versionId}/reviews`,
    {
      method: "POST",
      headers: { "X-CSRF-Token": csrfToken },
      body: { decision, rationale: rationale.trim() === "" ? null : rationale },
      acceptedStatuses: [200, 201],
    },
  );
}
