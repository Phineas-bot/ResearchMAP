import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { Icon } from "./Icon";

export interface Crumb {
  label: string;
  to?: string;
}

/** Page title with optional breadcrumb, description, status line and actions. */
export function PageHeader({
  title,
  breadcrumb,
  description,
  meta,
  actions,
}: {
  title: ReactNode;
  breadcrumb?: readonly Crumb[];
  description?: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="page-header">
      {breadcrumb ? (
        <nav aria-label="Breadcrumb" className="breadcrumb">
          <ol>
            {breadcrumb.map((crumb, index) => (
              <li key={`${crumb.label}-${index}`}>
                {index > 0 ? (
                  <Icon
                    name="chevronRight"
                    size={14}
                    className="breadcrumb__sep"
                  />
                ) : (
                  <Icon
                    name="chevronLeft"
                    size={16}
                    className="breadcrumb__back"
                  />
                )}
                {crumb.to ? (
                  <Link to={crumb.to}>{crumb.label}</Link>
                ) : (
                  <span aria-current="page">{crumb.label}</span>
                )}
              </li>
            ))}
          </ol>
        </nav>
      ) : null}
      <div className="page-header__row">
        <div className="page-header__text">
          <h1 className="page-header__title">{title}</h1>
          {description ? (
            <p className="page-header__description">{description}</p>
          ) : null}
          {meta ? <div className="page-header__meta">{meta}</div> : null}
        </div>
        {actions ? <div className="page-header__actions">{actions}</div> : null}
      </div>
    </div>
  );
}
