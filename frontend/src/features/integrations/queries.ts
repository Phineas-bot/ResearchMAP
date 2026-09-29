import { useQuery } from "@tanstack/react-query";

import { getRepositoryLink, repositoryKeys } from "./api";

export function useRepositoryLink(outputId: string) {
  return useQuery({
    queryKey: repositoryKeys.output(outputId),
    queryFn: ({ signal }) => getRepositoryLink(outputId, signal),
    retry: false,
  });
}
