import { useQuery } from "@tanstack/react-query";

import { getResearchWork, getWorkflow, researchWorkKeys } from "./api";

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
