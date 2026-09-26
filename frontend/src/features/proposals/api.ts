import { requestJson } from "../../api/client";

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

export interface ProposalSummary {
  id: string;
  title: string;
  research_type: ResearchType;
  status: "draft";
  department: { id: string; code: string; name: string };
  current_version_number: number;
  created_at: string;
  updated_at: string;
}

export interface ProposalDetail extends ProposalSummary {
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
  list: () => [...proposalKeys.all, "list"] as const,
  detail: (id: string) => [...proposalKeys.all, "detail", id] as const,
  revision: (id: string) => [...proposalKeys.all, "revision", id] as const,
};

export function listProposals(signal?: AbortSignal): Promise<ProposalPage> {
  return requestJson<ProposalPage>(`${API}/proposals?page_size=100`, {
    signal,
  });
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
  input: RevisionContent & { research_type: ResearchType },
): Promise<ProposalDetail> {
  return requestJson<ProposalDetail>(`${API}/proposals`, {
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken },
    body: input,
  });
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
