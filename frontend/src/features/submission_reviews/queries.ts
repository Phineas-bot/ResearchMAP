import { useQuery } from "@tanstack/react-query";

import { getReview, getReviews, reviewKeys } from "./api";

export function useReviews() {
  return useQuery({
    queryKey: reviewKeys.all,
    queryFn: ({ signal }) => getReviews(signal),
  });
}

export function useReview(id: string) {
  return useQuery({
    queryKey: reviewKeys.detail(id),
    queryFn: ({ signal }) => getReview(id, signal),
    enabled: Boolean(id),
  });
}
