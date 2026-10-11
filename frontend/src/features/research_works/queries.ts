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
import { NO_FILTER, type ResearchFilter } from "../semesters/filters";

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

/** The active role's views with counts, narrowed by a filter (RM-105). */
export function useSummary(filter: ResearchFilter = NO_FILTER, enabled = true) {
  return useQuery({
    queryKey: researchWorkKeys.filteredSummary(filter),
    queryFn: ({ signal }) => getSummary(filter, signal),
    enabled,
    retry: false,
  });
}

export function usePortfolio(
  view: ViewKey | null,
  filter: ResearchFilter = NO_FILTER,
) {
  return useQuery({
    queryKey: researchWorkKeys.view(view ?? "mine", filter),
    queryFn: ({ signal }) => listResearchWorks(view ?? "mine", filter, signal),
    enabled: view !== null,
    retry: false,
  });
}
