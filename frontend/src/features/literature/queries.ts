import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { Me } from "../identity/api";
import {
  findLiterature,
  getLiterature,
  type LiteratureSearch,
  literatureKeys,
} from "./api";

/** How often to look again while a search has not finished. */
export const SEARCH_POLL_MS = 3000;

export function isSearching(search: LiteratureSearch | null | undefined) {
  return search?.status === "queued" || search?.status === "running";
}

export function useLiterature(proposalId: string) {
  return useQuery({
    queryKey: literatureKeys.latest(proposalId),
    queryFn: ({ signal }) => getLiterature(proposalId, signal),
    retry: false,
    refetchInterval: (query) =>
      isSearching(query.state.data?.search) ? SEARCH_POLL_MS : false,
  });
}

export function useFindLiterature(me: Me, proposalId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (versionId: string) => findLiterature(me.csrf_token, versionId),
    onSuccess: (literature) => {
      queryClient.setQueryData(literatureKeys.latest(proposalId), literature);
    },
  });
}
