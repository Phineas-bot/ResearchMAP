import type { ReactNode } from "react";

import { cx } from "./cx";

export type TimelineTone = "neutral" | "accent" | "attention";

export interface TimelineEntry {
  key: string;
  tone?: TimelineTone;
  title: ReactNode;
  meta: ReactNode;
  /** Quoted words, such as a comment. */
  quote?: string | null;
}

/** Dated events joined by a line, newest first, as in the approved "Recent activity". */
export function Timeline({
  label,
  entries,
}: {
  label: string;
  entries: readonly TimelineEntry[];
}) {
  return (
    <ol className="timeline" aria-label={label}>
      {entries.map((entry) => (
        <li key={entry.key} className="timeline__item">
          <span
            className={cx(
              "timeline__dot",
              `timeline__dot--${entry.tone ?? "accent"}`,
            )}
            aria-hidden="true"
          />
          <div className="timeline__text">
            <p className="timeline__title">{entry.title}</p>
            <p className="timeline__meta">{entry.meta}</p>
            {entry.quote ? (
              <blockquote className="timeline__quote">{entry.quote}</blockquote>
            ) : null}
          </div>
        </li>
      ))}
    </ol>
  );
}
