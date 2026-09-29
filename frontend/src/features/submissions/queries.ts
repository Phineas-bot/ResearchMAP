import { useQuery } from "@tanstack/react-query";

import {
  getOutputs,
  getSubmissions,
  type SubmissionList,
  submissionKeys,
} from "./api";

// How often to look again while a version is still being scanned.
const SCAN_POLL_MS = 5000;

export function useOutputs(id: string) {
  return useQuery({
    queryKey: submissionKeys.outputs(id),
    queryFn: ({ signal }) => getOutputs(id, signal),
    retry: false,
  });
}

function scanning(data: SubmissionList | undefined): boolean {
  return (
    data?.items.some((item) =>
      item.versions.some((version) => version.scan_status === "PENDING_SCAN"),
    ) ?? false
  );
}

export function useSubmissions(id: string) {
  return useQuery({
    queryKey: submissionKeys.submissions(id),
    queryFn: ({ signal }) => getSubmissions(id, signal),
    retry: false,
    // A version waiting for its malware scan becomes Ready or Rejected on its own.
    refetchInterval: (query) =>
      scanning(query.state.data) ? SCAN_POLL_MS : false,
  });
}
