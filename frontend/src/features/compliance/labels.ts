import type { BadgeTone } from "../../ui/status";
import type {
  ComplianceStatus,
  EvidenceSpan,
  Finding,
  RuleOutcome,
  RuleType,
  Severity,
} from "./api";

/** "Checked" stays neutral: a finished check is not a verdict on the document. */
export const STATUS: Record<
  ComplianceStatus,
  { label: string; tone: BadgeTone }
> = {
  QUEUED: { label: "Queued", tone: "info" },
  PROCESSING: { label: "Checking", tone: "info" },
  COMPLETE: { label: "Checked", tone: "neutral" },
  FAILED: { label: "Check failed", tone: "danger" },
  NO_APPLICABLE_STANDARD: { label: "No standard applies", tone: "neutral" },
};

export const OUTCOME: Record<RuleOutcome, { label: string; tone: BadgeTone }> =
  {
    PASS: { label: "Pass", tone: "success" },
    FAIL: { label: "Fail", tone: "attention" },
    NOT_EVALUATED: { label: "Not evaluated", tone: "neutral" },
  };

export const SEVERITY: Record<Severity, string> = {
  INFO: "Info",
  WARNING: "Warning",
  ERROR: "Error",
};

export const RULE_TYPES: Record<RuleType, string> = {
  REQUIRED_SECTION: "Required section",
  MIN_REFERENCE_COUNT: "Minimum references",
  MAX_PDF_PAGE_COUNT: "Maximum PDF pages",
};

const REASONS: Record<string, string> = {
  unverified_section_evidence_unavailable: "No section headings were extracted",
  unverified_reference_evidence_unavailable: "No references were extracted",
  pagination_unavailable_for_document_type:
    "Page counts are only reliable for PDF files",
  page_count_unavailable: "The page count is unavailable",
};

function count(value: unknown, one: string, many: string): string {
  const n = Number(value);
  return `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;
}

/** What the rule asks for, from its configuration. */
export function expectedText(
  type: RuleType,
  expected: Record<string, unknown>,
): string {
  switch (type) {
    case "REQUIRED_SECTION":
      return `A section titled “${String(expected.section_title)}”`;
    case "MIN_REFERENCE_COUNT":
      return `At least ${count(expected.minimum, "reference", "references")}`;
    case "MAX_PDF_PAGE_COUNT":
      return `At most ${count(expected.maximum, "page", "pages")}`;
  }
}

/** What the check found, or why it could not evaluate the rule. */
export function actualText(finding: Finding): string {
  const actual = finding.actual_value;
  if (typeof actual.reason === "string") {
    return REASONS[actual.reason] ?? "The evidence was unavailable";
  }
  switch (finding.rule_type) {
    case "REQUIRED_SECTION":
      return actual.matched ? "Found" : "Not found";
    case "MIN_REFERENCE_COUNT":
      return count(actual.count, "reference", "references");
    case "MAX_PDF_PAGE_COUNT":
      return count(actual.page_count, "page", "pages");
  }
}

function spanText(span: EvidenceSpan): string {
  const characters = `characters ${span.start_offset.toLocaleString("en-GB")}–${span.end_offset.toLocaleString("en-GB")}`;
  return span.page_number === null
    ? characters.charAt(0).toUpperCase() + characters.slice(1)
    : `Page ${span.page_number}, ${characters}`;
}

/** The location of a matched section; reference lists are summarised by their count. */
export function locationText(finding: Finding): string | null {
  if (finding.rule_type !== "REQUIRED_SECTION") return null;
  const spans = finding.evidence.spans ?? [];
  return spans.length === 0 ? null : spans.map(spanText).join("; ");
}
