import { useQuery } from "@tanstack/react-query";

import { getOutputs, getSubmissions, submissionKeys } from "./api";

export function useOutputs(id: string) {
  return useQuery({
    queryKey: submissionKeys.outputs(id),
    queryFn: ({ signal }) => getOutputs(id, signal),
    retry: false,
  });
}

export function useSubmissions(id: string) {
  return useQuery({
    queryKey: submissionKeys.submissions(id),
    queryFn: ({ signal }) => getSubmissions(id, signal),
    retry: false,
  });
}
