import { useQuery } from "@tanstack/react-query";

import { isApiProblemError } from "../../api/client";
import {
  decisionKeys,
  getDecisions,
  getProposal,
  getRevision,
  listProposals,
  type ProposalDetail,
  proposalKeys,
  type ProposalStatus,
} from "./api";
import { NO_FILTER, type ResearchFilter } from "../semesters/filters";

export function useProposals(
  statuses: readonly ProposalStatus[] = [],
  filter: ResearchFilter = NO_FILTER,
) {
  return useQuery({
    queryKey: proposalKeys.list(statuses, filter),
    queryFn: ({ signal }) => listProposals(signal, statuses, filter),
    retry: false,
  });
}

export function useDecisions(proposalId: string, enabled = true) {
  return useQuery({
    queryKey: decisionKeys.proposal(proposalId),
    queryFn: ({ signal }) => getDecisions(proposalId, signal),
    enabled,
    retry: false,
  });
}

export function useProposal(id: string) {
  return useQuery({
    queryKey: proposalKeys.detail(id),
    queryFn: ({ signal }) => getProposal(id, signal),
    retry: false,
  });
}

export function useRevision(id: string) {
  return useQuery({
    queryKey: proposalKeys.revision(id),
    queryFn: ({ signal }) => getRevision(id, signal),
    retry: false,
  });
}

export function isNotFound(error: unknown): boolean {
  return isApiProblemError(error) && error.code === "not_found";
}

/** Revisions for the trail, linking each to its read-only page. */
export function trailOf(proposal: ProposalDetail) {
  return proposal.revisions.map((revision) => ({
    id: revision.id,
    number: revision.version_number,
    savedAt: revision.created_at,
    href:
      revision.version_number === proposal.current_version_number
        ? undefined
        : `/proposals/${proposal.id}/revisions/${revision.id}`,
  }));
}
