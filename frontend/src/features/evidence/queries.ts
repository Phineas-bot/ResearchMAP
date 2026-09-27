import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { isApiProblemError } from "../../api/client";
import type { Me } from "../identity/api";
import {
  type CheckReport,
  checkKeys,
  type CheckSummary,
  getCheckReport,
  getLatestChecks,
  startCheck,
} from "./api";

/** How often to look again while the worker has not finished a check. */
export const CHECK_POLL_MS = 3000;

export function isWorking(check: CheckSummary | null | undefined): boolean {
  return check?.state === "queued" || check?.state === "running";
}

/** The latest check of each proposal, keyed by proposal. Missing ones are not visible. */
export function useLatestChecks(proposalIds: readonly string[]) {
  return useQuery({
    queryKey: checkKeys.latest(proposalIds),
    queryFn: async ({ signal }) => {
      const latest = await getLatestChecks(proposalIds, signal);
      return Object.fromEntries(
        latest.items.map((item) => [item.proposal_id, item.latest]),
      ) as Record<string, CheckSummary | null>;
    },
    enabled: proposalIds.length > 0,
    retry: false,
    refetchInterval: (query) =>
      Object.values(query.state.data ?? {}).some(isWorking)
        ? CHECK_POLL_MS
        : false,
  });
}

export function useLatestCheck(proposalId: string) {
  const checks = useLatestChecks([proposalId]);
  return { ...checks, check: checks.data?.[proposalId] ?? null };
}

/** The report of a check that has finished; null while there is nothing to show. */
export function useCheckReport(versionId: string | null) {
  return useQuery({
    queryKey: checkKeys.report(versionId ?? "none"),
    queryFn: async ({ signal }): Promise<CheckReport | null> => {
      try {
        return await getCheckReport(versionId ?? "", signal);
      } catch (error) {
        if (isApiProblemError(error) && error.code === "analysis_not_run") {
          return null;
        }
        throw error;
      }
    },
    enabled: versionId !== null,
    retry: false,
    refetchInterval: (query) =>
      isWorking(query.state.data) ? CHECK_POLL_MS : false,
  });
}

export function useStartCheck(me: Me) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (versionId: string) => startCheck(me.csrf_token, versionId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: checkKeys.all });
    },
  });
}
