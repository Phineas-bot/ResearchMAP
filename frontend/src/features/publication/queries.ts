import { useQuery } from "@tanstack/react-query";

import {
  getOutput,
  getPublicationQueue,
  getPublicationRequest,
  getSourceVersions,
  publicationKeys,
} from "./api";

export function usePublicationOutput(outputId: string) {
  return useQuery({
    queryKey: publicationKeys.output(outputId),
    queryFn: ({ signal }) => getOutput(outputId, signal),
    enabled: Boolean(outputId),
  });
}

export function usePublicationSources(workId: string | undefined) {
  return useQuery({
    queryKey: publicationKeys.submissions(workId ?? ""),
    queryFn: ({ signal }) => getSourceVersions(workId ?? "", signal),
    enabled: Boolean(workId),
  });
}

export function usePublicationQueue(state: "PENDING" | "DECIDED") {
  return useQuery({
    queryKey: publicationKeys.queue(state),
    queryFn: ({ signal }) => getPublicationQueue(state, signal),
  });
}

export function usePublicationRequest(requestId: string) {
  return useQuery({
    queryKey: publicationKeys.detail(requestId),
    queryFn: ({ signal }) => getPublicationRequest(requestId, signal),
    enabled: Boolean(requestId),
  });
}
