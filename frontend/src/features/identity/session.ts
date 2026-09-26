import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import { fetchMe, type Me } from "./api";

export const SESSION_QUERY_KEY = ["identity", "me"] as const;

/** The signed-in session from the server; `null` means signed out. */
export function useSession() {
  return useQuery({
    queryKey: SESSION_QUERY_KEY,
    queryFn: ({ signal }) => fetchMe(signal),
    retry: false,
    staleTime: 60_000,
  });
}

export function useSetSession() {
  const queryClient = useQueryClient();
  return useCallback(
    (me: Me | null) => {
      queryClient.setQueryData(SESSION_QUERY_KEY, me);
    },
    [queryClient],
  );
}

/** Drop every cached query that belonged to the previous identity or role. */
export function useResetWorkspaceCache() {
  const queryClient = useQueryClient();
  return useCallback(
    (me: Me | null) => {
      queryClient.removeQueries({
        predicate: (query) => query.queryKey[0] !== SESSION_QUERY_KEY[0],
      });
      queryClient.setQueryData(SESSION_QUERY_KEY, me);
    },
    [queryClient],
  );
}
