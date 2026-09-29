import type { ResearchType } from "./api";

export const RESEARCH_TYPES: Record<ResearchType, string> = {
  BSC_PROJECT: "BSc project",
  MASTERS_THESIS: "Master's thesis",
  FACULTY_RESEARCH: "Faculty research",
};

/**
 * A datetime-local value ("2026-10-01T09:00") read as UTC, as the field is labelled.
 * The browser would otherwise read it in the viewer's own time zone.
 */
export function utcFromLocalInput(value: string): Date | null {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$/.test(value)) return null;
  const date = new Date(`${value.length === 16 ? `${value}:00` : value}Z`);
  return Number.isNaN(date.getTime()) ? null : date;
}
