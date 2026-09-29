import type { BadgeTone } from "../../ui/status";
import type { SubmissionVersion } from "./api";

interface VersionState {
  label: string;
  tone: BadgeTone;
  note?: string;
}

/** What a version's malware scan means for the people who can see it. */
export function versionState(version: SubmissionVersion): VersionState {
  switch (version.scan_status) {
    case "CLEAN":
      return { label: "Ready", tone: "success" };
    case "INFECTED":
      return {
        label: "Rejected",
        tone: "danger",
        note: "The malware scan found a threat, so this file stays unavailable. Upload a clean copy.",
      };
    case "PENDING_SCAN":
      return version.scan_unavailable
        ? {
            label: "Scan unavailable",
            tone: "warning",
            note: "The malware scanner can't be reached. The scan is retried automatically; until it passes, this file can't be downloaded or submitted.",
          }
        : {
            label: "Scanning",
            tone: "info",
            note: "Checking for malware. The file can be downloaded or submitted once the scan passes.",
          };
  }
}

export function fileSize(bytes: number): string {
  if (bytes >= 1024 * 1024) {
    return `${(bytes / (1024 * 1024)).toLocaleString("en-GB", { maximumFractionDigits: 1 })} MB`;
  }
  if (bytes >= 1024) {
    return `${Math.round(bytes / 1024).toLocaleString("en-GB")} KB`;
  }
  return `${bytes.toLocaleString("en-GB")} bytes`;
}
