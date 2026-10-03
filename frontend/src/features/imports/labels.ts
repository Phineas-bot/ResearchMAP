import type { BadgeTone } from "../../ui/status";
import type { BatchState, FileState, RecordStatus } from "./api";

export const BATCH_STATE: Record<
  BatchState,
  { label: string; tone: BadgeTone }
> = {
  STAGED: { label: "Staged", tone: "neutral" },
  VALIDATED: { label: "Validated", tone: "info" },
  APPROVED: { label: "Approved", tone: "success" },
  REJECTED: { label: "Rejected", tone: "warning" },
  COMMITTED: { label: "Committed", tone: "success" },
  SUPERSEDED: { label: "Superseded", tone: "neutral" },
};

export const RECORD_STATUS: Record<
  RecordStatus,
  { label: string; tone: BadgeTone }
> = {
  PENDING: { label: "Not validated", tone: "neutral" },
  VALID: { label: "Valid", tone: "success" },
  BLOCKED: { label: "Blocked", tone: "attention" },
  EXCLUDED: { label: "Excluded", tone: "neutral" },
  COMMITTED: { label: "Committed", tone: "success" },
};

export const FILE_STATE: Record<FileState, { label: string; tone: BadgeTone }> =
  {
    MISSING: { label: "No file", tone: "attention" },
    PENDING_SCAN: { label: "Scanning", tone: "info" },
    CLEAN: { label: "Scanned clean", tone: "success" },
    INFECTED: { label: "Rejected by scan", tone: "danger" },
  };

export const ROLE_LABEL = {
  lead: "Lead researcher",
  co_researcher: "Co-researcher",
  supervisor: "Supervisor",
} as const;

/** Projection progress in words; nothing here is a judgement on the research. */
export function progressLabel(value: string): {
  label: string;
  tone: BadgeTone;
} {
  switch (value) {
    case "COMPLETE":
    case "READY":
    case "SYNCED":
      return { label: "Done", tone: "success" };
    case "FAILED":
      return { label: "Failed", tone: "danger" };
    case "PARTIAL":
      return { label: "Partly processed", tone: "warning" };
    case "WAITING":
      return { label: "Waiting", tone: "neutral" };
    default:
      return { label: "In progress", tone: "info" };
  }
}

/** Which reported issues a research administrator can confirm as not a duplicate. */
export const DUPLICATE_SUBJECT: Record<string, string> = {
  EXISTING_DOCUMENT: "document",
  EXISTING_TITLE: "title",
  DUPLICATE_DOCUMENT_IN_BATCH: "batch_document",
  DUPLICATE_TITLE_IN_BATCH: "batch_title",
};

export const STAGES: { key: BatchState; label: string }[] = [
  { key: "STAGED", label: "Staged" },
  { key: "VALIDATED", label: "Validated" },
  { key: "APPROVED", label: "Approved" },
  { key: "COMMITTED", label: "Committed" },
];
