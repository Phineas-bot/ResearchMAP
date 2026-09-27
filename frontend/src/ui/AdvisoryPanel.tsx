import { type ReactNode, useId } from "react";

import { Icon } from "./Icon";
import { Rev } from "./When";

/**
 * The one style for AI, similarity and compliance output (design rule 5): a dashed
 * outline, the Advisory label, the revision the check ran on, an out-of-date
 * warning once the proposal has moved on, and the reminder that it only informs
 * review. Recorded facts use solid panels instead.
 */
export function AdvisoryPanel({
  title,
  ranOnRevision,
  currentRevision,
  ranAt,
  children,
  action,
}: {
  title: string;
  ranOnRevision: number;
  currentRevision: number;
  /** When the check ran, already formatted for display. */
  ranAt?: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
}) {
  const titleId = useId();
  const outOfDate = currentRevision > ranOnRevision;

  return (
    <section className="advisory" aria-labelledby={titleId}>
      <div className="advisory__head">
        <span className="advisory__label">
          <Icon name="info" size={15} />
          Advisory
        </span>
        <span className="advisory__provenance">
          Ran on <Rev n={ranOnRevision} />
          {ranAt ? <> · {ranAt}</> : null}
        </span>
      </div>
      <h3 id={titleId} className="advisory__title">
        {title}
      </h3>
      {outOfDate ? (
        <p className="advisory__stale">
          <Icon name="warning" size={15} />
          <span>
            Out of date: the proposal changed in <Rev n={currentRevision} />{" "}
            after this check ran.
          </span>
        </p>
      ) : null}
      {children ? <div className="advisory__body">{children}</div> : null}
      <p className="advisory__disclaimer">
        Informs review. It never approves or rejects a proposal.
      </p>
      {action ? <div className="advisory__action">{action}</div> : null}
    </section>
  );
}
