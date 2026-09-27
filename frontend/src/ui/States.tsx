import { type ReactNode, useId } from "react";

import { isApiProblemError } from "../api/client";
import { Button } from "./Button";
import { cx } from "./cx";
import { Icon, type IconName } from "./Icon";

/** Explains why a view has nothing to show and what to do next. */
export function EmptyState({
  title,
  children,
  actions,
  icon = "doc",
}: {
  title: string;
  children?: ReactNode;
  actions?: ReactNode;
  icon?: IconName;
}) {
  const titleId = useId();
  return (
    <section className="empty-state" aria-labelledby={titleId}>
      <span className="empty-state__icon">
        <Icon name={icon} size={28} />
      </span>
      <div className="empty-state__body">
        <h2 id={titleId} className="empty-state__title">
          {title}
        </h2>
        {children ? <div className="empty-state__text">{children}</div> : null}
        {actions ? <div className="empty-state__actions">{actions}</div> : null}
      </div>
    </section>
  );
}

/**
 * Placeholder rows shaped like the content that is loading, so nothing jumps when
 * it arrives. Screen readers hear the label once.
 */
export function Skeleton({
  label,
  rows = 3,
  variant = "rows",
}: {
  label: string;
  rows?: number;
  variant?: "rows" | "text";
}) {
  return (
    <div className={cx("skeleton", `skeleton--${variant}`)} role="status">
      <span className="visually-hidden">{label}</span>
      <div className="skeleton__frame" aria-hidden="true">
        {Array.from({ length: rows }, (_, index) => (
          <div className="skeleton__row" key={index}>
            <span className="skeleton__bar skeleton__bar--wide" />
            <span className="skeleton__bar skeleton__bar--short" />
          </div>
        ))}
      </div>
    </div>
  );
}

/**
 * A failure the person can act on: what happened, a retry when it may help, and
 * the request reference support needs.
 */
export function ProblemNotice({
  error,
  fallback,
  title,
  onRetry,
  retryLabel = "Try again",
  action,
  variant = "inline",
}: {
  error: unknown;
  /** Shown when the failure did not come from the API's problem envelope. */
  fallback: string;
  /** Page-level heading, such as "Your proposals couldn't be loaded". */
  title?: string;
  onRetry?: () => void;
  retryLabel?: string;
  action?: ReactNode;
  variant?: "inline" | "page";
}) {
  if (!error) return null;
  const problem = isApiProblemError(error) ? error : null;
  const message = problem?.message ?? fallback;

  return (
    <div className={cx("problem", `problem--${variant}`)} role="alert">
      <span className="problem__icon">
        <Icon name="alert" size={variant === "page" ? 22 : 18} />
      </span>
      <div className="problem__body">
        {title ? <h2 className="problem__title">{title}</h2> : null}
        <p className={title ? "problem__message" : "problem__title"}>
          {message}
        </p>
        {onRetry || action ? (
          <div className="problem__actions">
            {onRetry ? (
              <Button
                variant={variant === "page" ? "primary" : "secondary"}
                onClick={onRetry}
              >
                <Icon name="refresh" />
                {retryLabel}
              </Button>
            ) : null}
            {action}
          </div>
        ) : null}
        {problem ? (
          <div className="problem__reference">
            {variant === "page" ? (
              <p>
                If this keeps happening, give your administrator the reference
                below.
              </p>
            ) : null}
            <p>
              Reference: <span className="mono">{problem.requestId}</span>
            </p>
          </div>
        ) : null}
      </div>
    </div>
  );
}

/** Confirmation, warning or information that is not a failure. */
export function Notice({
  tone,
  title,
  children,
  role,
  actions,
}: {
  tone: "info" | "success" | "warning";
  title: ReactNode;
  children?: ReactNode;
  role?: "status" | "alert";
  actions?: ReactNode;
}) {
  const icon: IconName =
    tone === "success" ? "check" : tone === "warning" ? "warning" : "info";
  return (
    <div className={`notice notice--${tone}`} role={role}>
      <span className="notice__icon">
        <Icon name={icon} size={18} />
      </span>
      <div className="notice__body">
        <p className="notice__title">{title}</p>
        {children ? <div className="notice__text">{children}</div> : null}
        {actions ? <div className="notice__actions">{actions}</div> : null}
      </div>
    </div>
  );
}
