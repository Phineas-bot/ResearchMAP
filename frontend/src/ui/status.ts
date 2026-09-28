export type BadgeTone =
  "neutral" | "info" | "warning" | "attention" | "success" | "danger";

const WORKFLOW: Record<string, { label: string; tone: BadgeTone }> = {
  draft: { label: "Draft", tone: "neutral" },
  submitted: { label: "Submitted", tone: "info" },
  under_review: { label: "In review", tone: "warning" },
  revision_requested: { label: "Revision requested", tone: "attention" },
  approved: { label: "Approved", tone: "success" },
  rejected: { label: "Rejected", tone: "danger" },
  // ResearchWork status.
  active: { label: "Active", tone: "info" },
  completed: { label: "Completed", tone: "success" },
  archived: { label: "Archived", tone: "neutral" },
};

export function statusLabel(status: string): string {
  const known = WORKFLOW[status.toLowerCase()];
  if (known) return known.label;
  const words = status.toLowerCase().replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function statusTone(status: string): BadgeTone {
  return WORKFLOW[status.toLowerCase()]?.tone ?? "neutral";
}
