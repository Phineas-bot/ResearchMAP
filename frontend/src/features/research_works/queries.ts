import { useQuery } from "@tanstack/react-query";

import {
  type CandidateFor,
  getCandidates,
  getResearchWork,
  getSummary,
  getTeam,
  getWorkflow,
  listResearchWorks,
  researchWorkKeys,
  type ViewKey,
} from "./api";

export function useResearchWork(id: string) {
  return useQuery({
    queryKey: researchWorkKeys.detail(id),
    queryFn: ({ signal }) => getResearchWork(id, signal),
    retry: false,
  });
}

export function useWorkflow(id: string, enabled = true) {
  return useQuery({
    queryKey: researchWorkKeys.workflow(id),
    queryFn: ({ signal }) => getWorkflow(id, signal),
    enabled,
    retry: false,
  });
}

export function useTeam(id: string, enabled = true) {
  return useQuery({
    queryKey: researchWorkKeys.team(id),
    queryFn: ({ signal }) => getTeam(id, signal),
    enabled,
    retry: false,
  });
}

export function useCandidates(
  id: string,
  position: CandidateFor,
  search: string,
) {
  return useQuery({
    queryKey: researchWorkKeys.candidates(id, position, search),
    queryFn: ({ signal }) => getCandidates(id, position, search, signal),
    retry: false,
  });
}

export function useSummary(enabled = true) {
  return useQuery({
    queryKey: researchWorkKeys.summary,
    queryFn: ({ signal }) => getSummary(signal),
    enabled,
    retry: false,
  });
}

export function usePortfolio(view: ViewKey | null) {
  return useQuery({
    queryKey: researchWorkKeys.view(view ?? "mine"),
    queryFn: ({ signal }) => listResearchWorks(view ?? "mine", signal),
    enabled: view !== null,
    retry: false,
  });
}
