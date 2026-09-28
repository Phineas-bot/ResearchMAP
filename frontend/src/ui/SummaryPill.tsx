import { Link } from "react-router-dom";

import { cx } from "./cx";

export type PillTone = "neutral" | "info" | "attention" | "warning";

/**
 * A count that opens the records behind it, as in the approved review queue's summary
 * ("2 need a reviewer"). The count is exactly the length of the list it links to.
 */
export function SummaryPill({
  to,
  count,
  label,
  tone = "neutral",
}: {
  to: string;
  count: number;
  label: string;
  tone?: PillTone;
}) {
  return (
    <Link className={cx("summary-pill", `summary-pill--${tone}`)} to={to}>
      <strong className="num">{count}</strong> {label}
    </Link>
  );
}
