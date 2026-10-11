import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import { RESEARCH_TYPE_LABELS, type ResearchType } from "../proposals/api";
import { listSemesters, semesterKeys } from "./api";

/**
 * A staff list narrowed to one research type and one semester (RM-105). `semester` is
 * a semester id, "none" for works without one, or null for every semester.
 */
export interface ResearchFilter {
  researchType: ResearchType | null;
  semester: string | null;
}

export const NO_FILTER: ResearchFilter = { researchType: null, semester: null };

function researchTypeOf(value: string | null): ResearchType | null {
  return value !== null && value in RESEARCH_TYPE_LABELS
    ? (value as ResearchType)
    : null;
}

/** The filter lives in the address (`type`, `semester`), so links and reloads keep it. */
export function useResearchFilter(): [
  ResearchFilter,
  (next: ResearchFilter) => void,
] {
  const [params, setParams] = useSearchParams();
  const filter: ResearchFilter = {
    researchType: researchTypeOf(params.get("type")),
    semester: params.get("semester") || null,
  };
  const change = (next: ResearchFilter) => {
    setParams((current) => {
      const updated = new URLSearchParams(current);
      for (const [key, value] of [
        ["type", next.researchType],
        ["semester", next.semester],
      ] as const) {
        if (value) updated.set(key, value);
        else updated.delete(key);
      }
      return updated;
    });
  };
  return [filter, change];
}

export function isFiltered(filter: ResearchFilter): boolean {
  return filter.researchType !== null || filter.semester !== null;
}

/** The API's query parameters for a filter. */
export function filterParams(filter: ResearchFilter): [string, string][] {
  const entries: [string, string][] = [];
  if (filter.researchType) entries.push(["research_type", filter.researchType]);
  if (filter.semester) entries.push(["semester", filter.semester]);
  return entries;
}

/** A stable query-key part for a filter. */
export function filterKey(filter: ResearchFilter) {
  return [filter.researchType ?? "all", filter.semester ?? "all"] as const;
}

/** Every semester, newest first, for filters and for naming rows. */
export function useSemesters(selectable = false) {
  return useQuery({
    queryKey: semesterKeys.list(selectable),
    queryFn: ({ signal }) => listSemesters(selectable, signal),
    retry: false,
    staleTime: 5 * 60 * 1000,
  });
}
