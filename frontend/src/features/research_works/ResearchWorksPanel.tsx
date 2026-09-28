import { useId } from "react";
import { Link } from "react-router-dom";

import { ProblemNotice, Skeleton } from "../../ui/States";
import { type PillTone, SummaryPill } from "../../ui/SummaryPill";
import type { ViewKey } from "./api";
import { useSummary } from "./queries";

/** How each count reads on a pill: "2 waiting for you". */
const PILL_LABELS: Record<ViewKey, string> = {
  mine: "in your research",
  assigned: "assigned to you",
  department: "in your department",
  faculty: "in your faculty",
  waiting: "waiting for you",
  unassigned: "missing a supervisor or examiner",
  ready_to_archive: "ready to archive",
  archival: "completed or archived",
};
// Counts that ask for action stand out while they are above zero.
const TONES: Partial<Record<ViewKey, PillTone>> = {
  waiting: "attention",
  ready_to_archive: "attention",
  unassigned: "info",
};

/**
 * The dashboard's research-work counts for the active role. Each pill opens the list
 * behind it, and the list's total is the count on the pill.
 */
export function ResearchWorksPanel() {
  const titleId = useId();
  const summary = useSummary();

  if (summary.isPending)
    return <Skeleton label="Loading research works…" rows={1} />;
  if (summary.isError) {
    return (
      <ProblemNotice
        error={summary.error}
        title="Research works couldn't be loaded"
        fallback="Try again in a moment."
        onRetry={() => void summary.refetch()}
      />
    );
  }
  if (summary.data.length === 0) return null;

  return (
    <section className="panel" aria-labelledby={titleId}>
      <div className="panel__head">
        <h2 id={titleId} className="panel__title">
          Research works
        </h2>
        <Link className="link-quiet panel__note" to="/research">
          Open the list
        </Link>
      </div>
      <div className="panel__body work-summary">
        <ul className="summary-pills" aria-label="Research work counts">
          {summary.data.map((view) => (
            <li key={view.key}>
              <SummaryPill
                to={`/research?view=${view.key}`}
                count={view.count}
                label={PILL_LABELS[view.key]}
                tone={
                  view.count > 0 ? (TONES[view.key] ?? "neutral") : "neutral"
                }
              />
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
