import { useQuery } from "@tanstack/react-query";

import { NO_FILTER, type ResearchFilter } from "../semesters/filters";
import { getReview, getReviews, reviewKeys } from "./api";

export function useReviews(filter: ResearchFilter = NO_FILTER) {
  return useQuery({
    queryKey: reviewKeys.list(filter),
    queryFn: ({ signal }) => getReviews(filter, signal),
  });
}

export function useReview(id: string) {
  return useQuery({
    queryKey: reviewKeys.detail(id),
    queryFn: ({ signal }) => getReview(id, signal),
    enabled: Boolean(id),
  });
}
