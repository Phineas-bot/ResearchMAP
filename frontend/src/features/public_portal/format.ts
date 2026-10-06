/** Wording and formats shared by the public pages (RM-071, RM-097). */
import { RESEARCH_TYPE_LABELS } from "../proposals/api";
import { OUTPUT_TYPE_LABELS } from "../submissions/api";

export const VISIBILITY =
  "Only research the institution has approved for public release appears here. Internal submissions, reviews and integrity evidence are never public.";

const published = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

const utcExact = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "UTC",
});

/** The recorded UTC release time, shown in UTC so it matches the approved embargo. */
export function releaseTime(value: string): string {
  return utcExact.format(new Date(value)) + " UTC";
}

export function publishedOn(value: string): string {
  return published.format(new Date(value + "T00:00:00Z"));
}

export function researchType(value: string | null): string | null {
  if (value === null) return null;
  return (
    RESEARCH_TYPE_LABELS[value as keyof typeof RESEARCH_TYPE_LABELS] ?? value
  );
}

export function outputType(value: string | null): string | null {
  if (value === null) return null;
  return OUTPUT_TYPE_LABELS[value as keyof typeof OUTPUT_TYPE_LABELS] ?? value;
}
