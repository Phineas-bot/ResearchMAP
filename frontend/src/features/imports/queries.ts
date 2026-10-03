import { useQuery } from "@tanstack/react-query";

import { listDepartments } from "../identity/api";
import {
  getBatch,
  importKeys,
  listAreas,
  listBatches,
  searchPeople,
} from "./api";

const SCANNING_POLL_MS = 5000;

export function useBatches() {
  return useQuery({
    queryKey: importKeys.list(),
    queryFn: ({ signal }) => listBatches(signal),
  });
}

/** Refreshes while files are scanning or committed records are still projecting. */
export function useBatch(batchId: string) {
  return useQuery({
    queryKey: importKeys.batch(batchId),
    queryFn: ({ signal }) => getBatch(batchId, signal),
    enabled: Boolean(batchId),
    refetchInterval: (query) =>
      query.state.data?.records.some(
        (record) =>
          record.file.state === "PENDING_SCAN" ||
          (record.result !== null &&
            [
              record.result.processing,
              record.result.search,
              record.result.graph,
            ].some(
              (value) =>
                !["COMPLETE", "READY", "SYNCED", "FAILED", "PARTIAL"].includes(
                  value,
                ),
            )),
      )
        ? SCANNING_POLL_MS
        : false,
  });
}

export function useDepartments() {
  return useQuery({
    queryKey: ["departments", "all"],
    queryFn: ({ signal }) => listDepartments(signal),
    staleTime: 300_000,
  });
}

export function usePeopleSearch(batchId: string, query: string) {
  const term = query.trim();
  return useQuery({
    queryKey: importKeys.people(batchId, term),
    queryFn: ({ signal }) => searchPeople(batchId, term, signal),
    enabled: term.length >= 3,
  });
}

export function useAreas(batchId: string, enabled: boolean) {
  return useQuery({
    queryKey: importKeys.areas(batchId),
    queryFn: ({ signal }) => listAreas(batchId, signal),
    enabled,
    staleTime: 60_000,
  });
}
