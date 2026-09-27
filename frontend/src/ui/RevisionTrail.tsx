import { type ReactNode, useId } from "react";
import { Link } from "react-router-dom";

import { cx } from "./cx";
import { Icon } from "./Icon";
import { Rev, When } from "./When";

export interface TrailRevision {
  id: string;
  number: number;
  savedAt: string;
  /** Where to read this revision; omitted for the one on screen. */
  href?: string;
}

/**
 * The saved revisions of a proposal, newest first, each with who can see it.
 * Saved revisions never change, so every entry links to an exact record.
 */
export function RevisionTrail({
  revisions,
  currentNumber,
  visibility,
  pendingFrom,
  onShowAll,
  limit = 3,
}: {
  revisions: readonly TrailRevision[];
  currentNumber: number;
  /** Who can see each revision, for example "Only you can see it". */
  visibility: ReactNode;
  /** Shows an unsaved revision based on this one while editing. */
  pendingFrom?: number;
  onShowAll?: () => void;
  limit?: number;
}) {
  const titleId = useId();
  const newestFirst = [...revisions].sort((a, b) => b.number - a.number);
  const shown = newestFirst.slice(0, limit);

  return (
    <section className="panel trail" aria-labelledby={titleId}>
      <div className="panel__head">
        <h2 id={titleId} className="panel__title">
          Revision history
        </h2>
        <span className="panel__note">Saved revisions never change</span>
      </div>
      <ol className="trail__list">
        {pendingFrom === undefined ? null : (
          <li className="trail__item">
            <span className="rev-chip rev-chip--pending" aria-hidden="true">
              r{pendingFrom + 1}
            </span>
            <div className="trail__text">
              <span className="trail__line">
                <strong>Unsaved edits</strong>
              </span>
              <span className="trail__meta">
                Based on <Rev n={pendingFrom} />
              </span>
            </div>
          </li>
        )}
        {shown.map((revision) => {
          const current = revision.number === currentNumber;
          return (
            <li className="trail__item" key={revision.id}>
              <span
                className={cx("rev-chip", current && "rev-chip--current")}
                aria-hidden="true"
              >
                r{revision.number}
              </span>
              <div className="trail__text">
                <span className="trail__line">
                  <span className="visually-hidden">
                    Revision {revision.number}.{" "}
                  </span>
                  Saved <When value={revision.savedAt} />
                  {current ? " · current" : null}
                </span>
                <span className="trail__meta">
                  {visibility}
                  {revision.href ? (
                    <>
                      {" · "}
                      <Link className="link-quiet" to={revision.href}>
                        View <Rev n={revision.number} />
                      </Link>
                    </>
                  ) : null}
                </span>
              </div>
            </li>
          );
        })}
      </ol>
      {onShowAll && revisions.length > 0 ? (
        <div className="panel__foot">
          <button type="button" className="link-button" onClick={onShowAll}>
            <Icon name="history" />
            Show full history
          </button>
        </div>
      ) : null}
    </section>
  );
}
