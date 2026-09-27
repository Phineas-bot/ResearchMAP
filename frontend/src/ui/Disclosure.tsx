import { type ReactNode, useState } from "react";

import { cx } from "./cx";
import { Icon } from "./Icon";

const WIDE = "(min-width: 641px)";

function startsOpen(): boolean {
  return typeof window.matchMedia === "function"
    ? window.matchMedia(WIDE).matches
    : true;
}

/**
 * Supporting information that is open on wide screens and collapsed on phones
 * (design rule 8), using the native details element so it works without script.
 */
export function Disclosure({
  summary,
  children,
  className,
}: {
  summary: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const [open] = useState(startsOpen);
  return (
    <details className={cx("disclosure", className)} open={open}>
      <summary className="disclosure__summary">
        <span className="disclosure__title">{summary}</span>
        <Icon name="chevronDown" size={18} className="disclosure__chevron" />
      </summary>
      <div className="disclosure__body">{children}</div>
    </details>
  );
}
