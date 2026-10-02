import { useQuery } from "@tanstack/react-query";

import {
  assistanceKeys,
  type Claim,
  getAssistanceStatus,
  getRelatedWorkAssistance,
  getVersionAssistance,
} from "./api";

const QUEUED_POLL_MS = 5000;

export function useAssistanceStatus() {
  return useQuery({
    queryKey: assistanceKeys.status,
    queryFn: ({ signal }) => getAssistanceStatus(signal),
    staleTime: 60_000,
  });
}

/** Reports on one version; fetched only while assistance is switched on. */
export function useVersionAssistance(versionId: string, enabled: boolean) {
  return useQuery({
    queryKey: assistanceKeys.version(versionId),
    queryFn: ({ signal }) => getVersionAssistance(versionId, signal),
    enabled,
    refetchInterval: (query) =>
      query.state.data?.items.some((report) => report.status === "QUEUED")
        ? QUEUED_POLL_MS
        : false,
  });
}

export function useRelatedWorkAssistance(workId: string, enabled: boolean) {
  return useQuery({
    queryKey: assistanceKeys.related(workId),
    queryFn: ({ signal }) => getRelatedWorkAssistance(workId, signal),
    enabled,
    refetchInterval: (query) =>
      query.state.data?.items.some((report) => report.status === "QUEUED")
        ? QUEUED_POLL_MS
        : false,
  });
}

export interface MetadataSuggestion {
  reportId: string;
  claim: Claim;
}

/**
 * The newest supported, current AI suggestion for one field of a version, so a person
 * can copy it into their RM-033 correction. Unsupported or out-of-date suggestions are
 * never offered for copying.
 */
export function useMetadataSuggestion(
  versionId: string,
  field: Claim["field"],
): MetadataSuggestion | null {
  const status = useAssistanceStatus();
  const enabled = status.data !== undefined && status.data.state !== "disabled";
  const reports = useVersionAssistance(versionId, enabled);
  for (const report of reports.data?.items ?? []) {
    if (report.task !== "METADATA" || report.status !== "COMPLETE") continue;
    if (report.stale) continue;
    const claim = report.claims.find(
      (item) => item.field === field && item.support === "SUPPORTED",
    );
    // A newer report without a cited value for this field doesn't hide an older one.
    if (claim) return { reportId: report.id, claim };
  }
  return null;
}
