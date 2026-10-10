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
  PDF_PAGE_COUNT: "PDF pages",
  ABSTRACT_WORD_COUNT: "Abstract words",
  KEYWORD_COUNT: "Keywords",
  MAIN_TEXT_WORD_COUNT: "Main-text words",
};

/** What each range check counts, singular and plural (RM-107). */
const UNITS: Record<
  | "PDF_PAGE_COUNT"
  | "ABSTRACT_WORD_COUNT"
  | "KEYWORD_COUNT"
  | "MAIN_TEXT_WORD_COUNT",
  [string, string]
> = {
  PDF_PAGE_COUNT: ["page", "pages"],
  ABSTRACT_WORD_COUNT: ["word in the abstract", "words in the abstract"],
  KEYWORD_COUNT: ["keyword", "keywords"],
  MAIN_TEXT_WORD_COUNT: ["word in the main text", "words in the main text"],
};

const REASONS: Record<string, string> = {
  unverified_section_evidence_unavailable: "No section headings were extracted",
  unverified_reference_evidence_unavailable: "No references were extracted",
  pagination_unavailable_for_document_type:
    "Page counts are only reliable for PDF files",
  page_count_unavailable: "The page count is unavailable",
  text_unavailable: "The document's text is unavailable",
  abstract_not_found: "No abstract was found",
  keywords_not_found: "No keyword list was found",
  main_text_start_not_found: "No introduction or first chapter was found",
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
    case "REQUIRED_SECTION": {
      const others = Array.isArray(expected.alternatives)
        ? expected.alternatives.map(String)
        : [];
      return others.length === 0
        ? `A section titled “${String(expected.section_title)}”`
        : `A section titled “${String(expected.section_title)}”, or ${others.map((title) => `“${title}”`).join(" or ")}`;
    }
    case "MIN_REFERENCE_COUNT":
      return `At least ${count(expected.minimum, "reference", "references")}`;
    case "MAX_PDF_PAGE_COUNT":
      return `At most ${count(expected.maximum, "page", "pages")}`;
    default: {
      const [one, many] = UNITS[type];
      const low = expected.minimum;
      const high = expected.maximum;
      if (low !== undefined && high !== undefined) {
        return `From ${Number(low).toLocaleString("en-GB")} to ${count(high, one, many)}`;
      }
      return low !== undefined
        ? `At least ${count(low, one, many)}`
        : `At most ${count(high, one, many)}`;
    }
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
    case "KEYWORD_COUNT": {
      const found = Array.isArray(actual.keywords)
        ? `: ${actual.keywords.map(String).join(", ")}`
        : "";
      return `${count(actual.count, "keyword", "keywords")}${found}`;
    }
    default: {
      const [one, many] = UNITS[finding.rule_type];
      return count(actual.count, one, many);
    }
  }
}

function spanText(span: EvidenceSpan): string {
  const characters = `characters ${span.start_offset.toLocaleString("en-GB")}–${span.end_offset.toLocaleString("en-GB")}`;
  return span.page_number === null
    ? characters.charAt(0).toUpperCase() + characters.slice(1)
    : `Page ${span.page_number}, ${characters}`;
}

/**
 * Where a matched section, abstract, keyword list or main text was found; reference lists
 * and page counts are summarised by their count.
 */
export function locationText(finding: Finding): string | null {
  if (
    finding.rule_type === "MIN_REFERENCE_COUNT" ||
    finding.rule_type === "MAX_PDF_PAGE_COUNT" ||
    finding.rule_type === "PDF_PAGE_COUNT"
  ) {
    return null;
  }
  const spans = finding.evidence.spans ?? [];
  return spans.length === 0 ? null : spans.map(spanText).join("; ");
}
