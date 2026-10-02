import type { BadgeTone } from "../../ui/status";
import type {
  AssistanceTask,
  Claim,
  ReportStatus,
  StaleReason,
  UnsupportedReason,
} from "./api";

/** "Ready" stays neutral: finished assistance is not a verdict on the work. */
export const STATUS: Record<ReportStatus, { label: string; tone: BadgeTone }> =
  {
    QUEUED: { label: "Queued", tone: "info" },
    COMPLETE: { label: "Ready", tone: "neutral" },
    UNAVAILABLE: { label: "Couldn't run", tone: "warning" },
    NO_CHANGES: { label: "No changes", tone: "neutral" },
  };

export const TASK_TITLES: Record<AssistanceTask, string> = {
  SUMMARY: "AI summary",
  METADATA: "AI metadata suggestions",
  RESEARCH_AREAS: "AI research-area suggestions",
  VERSION_CHANGES: "AI summary of changes",
  RELATED_WORK: "AI explanation of the relationship",
};

/** Why no assistance was produced, in words. The manual workflow is unaffected. */
export function unavailableText(reason: string | null): string {
  switch (reason) {
    case "disabled":
      return "AI assistance was turned off before this could run.";
    case "egress_denied":
      return "Institutional policy doesn't allow this content to be sent to the configured model.";
    case "circuit_open":
    case "provider_unavailable":
      return "The AI model wasn't available.";
    case "timeout":
      return "The AI model took too long to answer.";
    case "invalid_output":
      return "The AI model's answer didn't meet the required format, so it was discarded.";
    case "source_unavailable":
      return "The document's text changed or is no longer available, so nothing was sent.";
    default:
      return "No assistance was produced.";
  }
}

export const UNSUPPORTED: Record<UnsupportedReason, string> = {
  NO_DOCUMENT_EVIDENCE: "Unsupported: no passage of the document was cited.",
  VALUE_NOT_IN_CITED_PASSAGE: "Unsupported: not found in the cited passage.",
  NOT_FOUND_IN_DOCUMENT: "The model didn't find this in the document.",
};

const STALE: Record<StaleReason, string> = {
  NEWER_VERSION: "a newer version has been processed",
  SOURCE_CHANGED: "one of the works has a newer indexed version",
  MODEL_CHANGED: "the AI model has changed",
  PROMPT_CHANGED: "the assistance instructions have changed",
  TAXONOMY_CHANGED: "the research-area taxonomy has changed",
};

export function staleText(reasons: readonly StaleReason[]): string | null {
  if (reasons.length === 0) return null;
  const parts = reasons.map((reason) => STALE[reason]);
  const joined =
    parts.length === 1
      ? parts[0]
      : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
  return `Out of date: ${joined} since this ran.`;
}

const FIELD: Record<NonNullable<Claim["field"]>, string> = {
  TITLE: "Title",
  ABSTRACT: "Abstract",
  KEYWORDS: "Keywords",
};

export function claimLabel(claim: Claim): string | null {
  if (claim.field) return FIELD[claim.field];
  return null;
}

export const DISCLAIMER =
  "AI assistance informs your judgement. It changes no record and makes no academic decision.";
