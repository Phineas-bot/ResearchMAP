import type { ReactNode } from "react";

import { AdvisoryPanel } from "../../ui/AdvisoryPanel";
import { Button } from "../../ui/Button";
import { Icon } from "../../ui/Icon";
import { ProblemNotice, Skeleton } from "../../ui/States";
import { ExactTime, Rev, When } from "../../ui/When";
import type { Me } from "../identity/api";
import type { CheckSummary } from "./api";
import {
  isWorking,
  useCheckReport,
  useLatestCheck,
  useStartCheck,
} from "./queries";
import { comparedWith, summaryOf } from "./wording";

export type CheckAudience = "owner" | "department";

export interface CheckReference {
  /** The revision the reader works from: current for owners, submitted for coordinators. */
  id: string;
  number: number;
}

const TITLE = "Related-work check";

/** Researchers see relative times; coordinators see exact ones (design rule 2). */
export function CheckTime({
  value,
  audience,
}: {
  value: string;
  audience: CheckAudience;
}) {
  return audience === "owner" ? (
    <When value={value} />
  ) : (
    <ExactTime value={value} />
  );
}

function modelChanged(check: CheckSummary): boolean {
  return (
    check.out_of_date && check.version_number >= check.reference_version_number
  );
}

/**
 * The state of the latest related-work check, with the one action that fits it:
 * run, wait, read the report, run again, or try again.
 */
export function CheckPanel({
  me,
  proposalId,
  reference,
  audience,
  onViewReport,
  headingLevel = 3,
}: {
  me: Me;
  proposalId: string;
  reference: CheckReference;
  audience: CheckAudience;
  /** Omitted where the report is already on screen. */
  onViewReport?: () => void;
  headingLevel?: 2 | 3;
}) {
  const latest = useLatestCheck(proposalId);
  const check = latest.check;
  const report = useCheckReport(
    check?.state === "completed" ? check.version_id : null,
  );
  const start = useStartCheck(me);

  if (latest.isPending) {
    return <Skeleton label="Loading the related-work check…" rows={2} />;
  }
  if (latest.isError) {
    return (
      <ProblemNotice
        error={latest.error}
        fallback="The related-work check couldn't be loaded. Nothing was changed."
        onRetry={() => void latest.refetch()}
      />
    );
  }

  const run = (label: ReactNode) => (
    <Button
      variant="advisory"
      size="sm"
      disabled={start.isPending}
      onClick={() => start.mutate(reference.id)}
    >
      {start.isPending ? "Starting…" : label}
    </Button>
  );
  const runOnReference = (verb: string) =>
    run(
      <>
        {verb} <Rev n={reference.number} />
      </>,
    );
  const startProblem = start.isError ? (
    <ProblemNotice
      error={start.error}
      fallback="The check couldn't be started. Try again in a moment."
    />
  ) : null;
  const shared = { title: TITLE, headingLevel } as const;

  if (check === null) {
    return (
      <div className="check-panel" aria-live="polite">
        <AdvisoryPanel {...shared} action={runOnReference("Run on")}>
          <p>
            Compares <Rev n={reference.number} /> with the other{" "}
            {audience === "owner"
              ? "proposals you can open"
              : "proposals submitted in your department"}
            . It usually takes under a minute.
          </p>
        </AdvisoryPanel>
        {startProblem}
      </div>
    );
  }

  if (isWorking(check)) {
    return (
      <div className="check-panel" aria-live="polite">
        <AdvisoryPanel
          {...shared}
          provenance={
            <>
              Started{" "}
              <CheckTime value={check.requested_at} audience={audience} />
            </>
          }
        >
          <p className="advisory__working">
            <Icon name="refresh" size={15} />
            <span>
              Running on <Rev n={check.version_number} />. This panel updates
              when it finishes.
            </span>
          </p>
        </AdvisoryPanel>
      </div>
    );
  }

  if (check.state === "failed") {
    const older = check.version_number < reference.number;
    return (
      <div className="check-panel" aria-live="polite">
        <AdvisoryPanel
          {...shared}
          provenance={
            <>
              Tried on <Rev n={check.version_number} /> ·{" "}
              <CheckTime value={check.requested_at} audience={audience} />
            </>
          }
          action={older ? runOnReference("Run on") : run("Try again")}
        >
          <p className="advisory__failed">
            <Icon name="alert" size={15} />
            <span>
              The check couldn't run, so there are no results. The proposal is
              not affected.
            </span>
          </p>
          {check.failure_reference ? (
            <p className="muted">
              If it keeps failing, give support this reference:{" "}
              <span className="mono">{check.failure_reference}</span>
            </p>
          ) : null}
        </AdvisoryPanel>
        {startProblem}
      </div>
    );
  }

  const stale = check.out_of_date;
  const matches = report.data?.matches ?? [];
  return (
    <div className="check-panel" aria-live="polite">
      <AdvisoryPanel
        {...shared}
        ranOnRevision={check.version_number}
        currentRevision={reference.number}
        ranAt={
          check.completed_at ? (
            <CheckTime value={check.completed_at} audience={audience} />
          ) : undefined
        }
        outOfDate={
          modelChanged(check)
            ? "Out of date: the model changed after this check ran."
            : undefined
        }
        action={
          stale ? (
            <>
              {runOnReference("Run again on")}
              {onViewReport ? (
                <button
                  type="button"
                  className="link-button"
                  onClick={onViewReport}
                >
                  View the <Rev n={check.version_number} /> report
                </button>
              ) : null}
            </>
          ) : onViewReport ? (
            <Button variant="advisory" size="sm" onClick={onViewReport}>
              View report
            </Button>
          ) : (
            run("Run again")
          )
        }
      >
        <p>
          {report.data ? summaryOf(report.data, matches) : comparedWith(check)}
        </p>
      </AdvisoryPanel>
      {startProblem}
    </div>
  );
}

/** The check's state in a list, such as the review queue. */
export function RelatedWorkPill({ check }: { check: CheckSummary | null }) {
  if (check === null) {
    return <span className="advisory-pill advisory-pill--none">Not run</span>;
  }
  if (isWorking(check)) {
    return (
      <span className="advisory-pill">
        <Icon name="refresh" size={13} />
        Running
      </span>
    );
  }
  if (check.state === "failed") {
    return (
      <span className="advisory-pill advisory-pill--failed">
        <Icon name="alert" size={13} />
        Couldn't run
      </span>
    );
  }
  if (check.out_of_date) {
    return (
      <span className="advisory-pill advisory-pill--stale">
        <Icon name="warning" size={13} />
        Out of date
      </span>
    );
  }
  return (
    <span className="advisory-pill">
      <Icon name="info" size={13} />
      Ready
    </span>
  );
}
