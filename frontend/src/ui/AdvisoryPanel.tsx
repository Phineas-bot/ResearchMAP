import { type ReactNode, useId } from "react";

import { Icon } from "./Icon";
import { Rev } from "./When";

/**
 * The one style for AI, similarity and compliance output (design rule 5): a dashed
 * outline, the Advisory label, the revision it ran on, an out-of-date warning
 * once the proposal has moved on, and the reminder that it only informs review.
 * Recorded facts use solid panels instead.
 *
 * Before a check has a result (not run, running, failed), pass `provenance`
 * instead of `ranOnRevision`, for example "Started just now".
 */
export function AdvisoryPanel({
  title,
  ranOnRevision,
  currentRevision,
  ranAt,
  provenance,
  outOfDate,
  headingLevel = 3,
  children,
  action,
  disclaimer = "Informs review. It never approves or rejects a proposal.",
}: {
  title: string;
  /** The revision the check ran on. */
  ranOnRevision?: number;
  /** The revision the reader works from; a newer one makes the check out of date. */
  currentRevision?: number;
  /** When the check ran, already formatted for display. */
  ranAt?: ReactNode;
  /** Shown instead of "Ran on" when the check has no result. */
  provenance?: ReactNode;
  /** An out-of-date reason other than a newer revision, such as a changed model. */
  outOfDate?: ReactNode;
  headingLevel?: 2 | 3;
  children?: ReactNode;
  action?: ReactNode;
  /** What the finding can and can't do, for evidence that isn't about a proposal. */
  disclaimer?: ReactNode;
}) {
  const titleId = useId();
  const Heading = headingLevel === 2 ? "h2" : "h3";
  const newerRevision =
    ranOnRevision !== undefined &&
    currentRevision !== undefined &&
    currentRevision > ranOnRevision;

  return (
    <section className="advisory" aria-labelledby={titleId}>
      <div className="advisory__head">
        <span className="advisory__label">
          <Icon name="info" size={15} />
          Advisory
        </span>
        {ranOnRevision !== undefined ? (
          <span className="advisory__provenance">
            Ran on <Rev n={ranOnRevision} />
            {ranAt ? <> · {ranAt}</> : null}
          </span>
        ) : provenance ? (
          <span className="advisory__provenance">{provenance}</span>
        ) : null}
      </div>
      <Heading id={titleId} className="advisory__title">
        {title}
      </Heading>
      {newerRevision ? (
        <p className="advisory__stale">
          <Icon name="warning" size={15} />
          <span>
            Out of date: the proposal changed in <Rev n={currentRevision} />{" "}
            after this check ran.
          </span>
        </p>
      ) : outOfDate ? (
        <p className="advisory__stale">
          <Icon name="warning" size={15} />
          <span>{outOfDate}</span>
        </p>
      ) : null}
      {children ? <div className="advisory__body">{children}</div> : null}
      <p className="advisory__disclaimer">{disclaimer}</p>
      {action ? <div className="advisory__action">{action}</div> : null}
    </section>
  );
}
