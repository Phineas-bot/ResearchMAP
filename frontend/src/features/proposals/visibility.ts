import type { IconName } from "../../ui/Icon";

export interface Visibility {
  icon: IconName;
  /** Column text, as in "Who can see it: Only you". */
  short: string;
  /** Sentence form for detail views. */
  sentence: string;
}

/**
 * Design rule 6: every proposal states who can see it. The wording follows the
 * visibility policy approved on 2026-09-26 (docs/api/proposals.md).
 */
export function visibilityOf(status: string): Visibility {
  switch (status.toLowerCase()) {
    case "submitted":
    case "under_review":
      // Reviewer access arrives with RM-025; until then only the coordinator reads it.
      return {
        icon: "eye",
        short: "You and your coordinator",
        sentence: "You and your department coordinator can see it",
      };
    case "revision_requested":
      return {
        icon: "eye",
        short: "Your coordinator sees the submitted revision",
        sentence:
          "Your coordinator keeps the submitted revision; new revisions stay private until you resubmit",
      };
    case "approved":
    case "rejected":
      // Wider organizational access arrives with RM-025; until then only the
      // owner and the department's coordinators read decided proposals.
      return {
        icon: "eye",
        short: "You and your coordinator",
        sentence: "You and your department coordinator can see it",
      };
    default:
      return {
        icon: "lock",
        short: "Only you",
        sentence: "Only you can see it",
      };
  }
}

/** The approved policy, shown beside proposal lists. */
export const VISIBILITY_POLICY: readonly { status: string; who: string }[] = [
  { status: "Draft", who: "Only you" },
  {
    status: "Submitted or in review",
    who: "You, your department coordinator and assigned reviewers",
  },
  {
    status: "Revision requested",
    who: "Your coordinator keeps the submitted revision. New revisions stay private until you resubmit.",
  },
  {
    status: "Approved or rejected",
    who: "People in the authorized organizational scope, subject to the retention policy",
  },
];
