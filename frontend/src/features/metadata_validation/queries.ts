import { useQuery } from "@tanstack/react-query";

import { getWorkMetadata, metadataKeys } from "./api";

export function useWorkMetadata(id: string) {
  return useQuery({
    queryKey: metadataKeys.work(id),
    queryFn: ({ signal }) => getWorkMetadata(id, signal),
    retry: false,
  });
}
