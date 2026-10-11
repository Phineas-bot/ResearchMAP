import { useQuery } from "@tanstack/react-query";

import {
  getOutput,
  getPublicationOptions,
  getPublicationQueue,
  getPublicationRequest,
  getSourceVersions,
  publicationKeys,
} from "./api";
import { NO_FILTER, type ResearchFilter } from "../semesters/filters";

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

export function usePublicationQueue(
  state: "PENDING" | "DECIDED",
  filter: ResearchFilter = NO_FILTER,
) {
  return useQuery({
    queryKey: publicationKeys.queue(state, filter),
    queryFn: ({ signal }) => getPublicationQueue(state, filter, signal),
  });
}

export function usePublicationRequest(requestId: string) {
  return useQuery({
    queryKey: publicationKeys.detail(requestId),
    queryFn: ({ signal }) => getPublicationRequest(requestId, signal),
    enabled: Boolean(requestId),
  });
}

export function usePublicationOptions(outputId: string) {
  return useQuery({
    queryKey: publicationKeys.options(outputId),
    queryFn: ({ signal }) => getPublicationOptions(outputId, signal),
    enabled: Boolean(outputId),
  });
}
