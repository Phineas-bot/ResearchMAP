import {
  type MouseEvent,
  type ReactNode,
  useEffect,
  useId,
  useRef,
} from "react";

import { Icon } from "./Icon";

export interface SummaryItem {
  /** Id of the control to focus; items without one describe the whole form. */
  fieldId?: string;
  label?: string;
  message: string;
}

function focusField(event: MouseEvent<HTMLAnchorElement>, fieldId: string) {
  const field = document.getElementById(fieldId);
  if (!field) return;
  event.preventDefault();
  field.focus();
  field.scrollIntoView?.({ block: "center" });
}

/**
 * Lists every problem after a failed submit, each linked to its field. Focus moves
 * here whenever `focusKey` changes, so keyboard and screen reader users start at
 * the list of problems.
 */
export function ErrorSummary({
  action,
  items,
  focusKey,
  children,
}: {
  /** Completes "Fix N problems before …", for example "saving". */
  action: string;
  items: SummaryItem[];
  focusKey: number;
  children?: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();

  useEffect(() => {
    if (focusKey > 0) ref.current?.focus();
  }, [focusKey]);

  if (items.length === 0) return null;
  const count = items.length === 1 ? "1 problem" : `${items.length} problems`;

  return (
    <div
      ref={ref}
      className="error-summary"
      role="alert"
      tabIndex={-1}
      aria-labelledby={titleId}
    >
      <h2 id={titleId} className="error-summary__title">
        <Icon name="alert" size={18} />
        <span>
          Fix {count} before {action}
        </span>
      </h2>
      <ul className="error-summary__list">
        {items.map(({ fieldId, label, message }) => (
          <li key={`${fieldId ?? "form"}-${message}`}>
            {fieldId ? (
              <a
                href={`#${fieldId}`}
                onClick={(event) => focusField(event, fieldId)}
              >
                {label}: {message}
              </a>
            ) : (
              message
            )}
          </li>
        ))}
      </ul>
      {children ? <div className="error-summary__note">{children}</div> : null}
    </div>
  );
}
