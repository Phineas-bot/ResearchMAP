import type { BadgeTone } from "../../ui/status";
import type { CandidateStatus, MetadataCandidate, MetadataField } from "./api";

export const FIELD_LABELS: Record<MetadataField, string> = {
  TITLE: "Document title",
  ABSTRACT: "Abstract",
  KEYWORDS: "Keywords",
};

export const STATUS: Record<
  CandidateStatus,
  { label: string; tone: BadgeTone }
> = {
  PENDING: { label: "Awaiting validation", tone: "info" },
  ACCEPTED: { label: "Accepted", tone: "success" },
  CORRECTED: { label: "Corrected", tone: "success" },
  REJECTED: { label: "Rejected", tone: "danger" },
  SUPERSEDED: { label: "Superseded", tone: "neutral" },
};

const CONFIDENCE: Record<MetadataCandidate["confidence"], string> = {
  LABELED: "found under its heading or label",
  POSITIONAL: "inferred from its position",
  NOT_APPLICABLE: "nothing found",
};

/** Where the suggestion came from in the processed text, and how it was found. */
export function sourceText(candidate: MetadataCandidate): string {
  const { page_number, start_offset, end_offset } = candidate.source;
  const span =
    start_offset === null || end_offset === null
      ? null
      : `characters ${start_offset.toLocaleString("en-GB")}–${end_offset.toLocaleString("en-GB")}`;
  const place = [
    page_number === null ? null : `page ${page_number}`,
    span,
  ].filter((item) => item !== null);
  return [place.join(", "), CONFIDENCE[candidate.confidence]]
    .filter((item) => item !== "")
    .join(" · ");
}

/** Split a typed keyword list the way the server does, keeping the first spelling. */
export function splitKeywords(value: string): string[] {
  const seen = new Set<string>();
  const kept: string[] = [];
  for (const part of value.split(/[;,]/)) {
    const keyword = part.replace(/\s+/g, " ").trim().replace(/\.+$/, "").trim();
    const folded = keyword.toLocaleLowerCase();
    if (keyword && !seen.has(folded)) {
      seen.add(folded);
      kept.push(keyword);
    }
  }
  return kept;
}
