import { formatExact, formatWhen } from "./time";

/** A relative or short date that shows the exact timestamp on hover. */
export function When({ value }: { value: string }) {
  return (
    <time dateTime={value} title={formatExact(value)}>
      {formatWhen(value)}
    </time>
  );
}

export function ExactTime({ value }: { value: string }) {
  return <time dateTime={value}>{formatExact(value)}</time>;
}

/**
 * Design rule 3: revision identifiers use monospace ("r3"). Assistive technology
 * hears "revision 3".
 */
export function Rev({ n }: { n: number }) {
  return (
    <span className="rev">
      <span className="mono" aria-hidden="true">
        r{n}
      </span>
      <span className="visually-hidden">revision {n}</span>
    </span>
  );
}
