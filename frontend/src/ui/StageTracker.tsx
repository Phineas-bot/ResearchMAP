import type { ReactNode } from "react";

import { cx } from "./cx";

export type StageState = "done" | "current" | "upcoming" | "skipped";

export interface TrackerStage {
  key: string;
  label: string;
  state: StageState;
  /** A date, or who acts next, under the label. */
  caption?: ReactNode;
}

const STATE_TEXT: Record<StageState, string> = {
  done: ", done",
  current: ", current stage",
  upcoming: "",
  skipped: ", not needed",
};

/**
 * Ordered stages with the current one marked, as in the approved dashboard: dots and
 * labels on wide screens, one bar per stage and "Stage n of m" on phones.
 */
export function StageTracker({
  label,
  stages,
}: {
  label: string;
  stages: readonly TrackerStage[];
}) {
  const index = stages.findIndex((stage) => stage.state === "current");
  const current = index >= 0 ? stages[index] : undefined;
  return (
    <div className="tracker">
      <ol className="tracker__steps" aria-label={label}>
        {stages.map((stage) => (
          <li
            key={stage.key}
            className={cx("tracker__step", `tracker__step--${stage.state}`)}
            aria-current={stage.state === "current" ? "step" : undefined}
          >
            <span className="tracker__dot" aria-hidden="true" />
            <span className="tracker__label">
              {stage.label}
              <span className="visually-hidden">{STATE_TEXT[stage.state]}</span>
            </span>
            {stage.caption ? (
              <span className="tracker__caption">{stage.caption}</span>
            ) : null}
          </li>
        ))}
      </ol>
      {current ? (
        <div className="tracker__compact">
          <div className="tracker__bars" aria-hidden="true">
            {stages.map((stage) => (
              <span
                key={stage.key}
                className={cx("tracker__bar", `tracker__bar--${stage.state}`)}
              />
            ))}
          </div>
          <p className="tracker__summary">
            Stage {index + 1} of {stages.length} ·{" "}
            <strong className="tracker__summary-current">
              {current.label}
            </strong>
            {current.caption ? <> · {current.caption}</> : null}
          </p>
        </div>
      ) : null}
    </div>
  );
}
