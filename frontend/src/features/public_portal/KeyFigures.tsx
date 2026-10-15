import { Popover } from "radix-ui";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { useReducedMotion } from "../../design/motion";
import { Icon } from "../../ui/Icon";
import {
  type PublicCount,
  type PublicOrganization,
  publicSearchUrl,
} from "./api";
import { CountRow } from "./CountRow";
import { PUBLIC_HOME } from "./PublicPortalPages";

const COUNT_MS = 1000;
const CLOSE_MS = 200;

/**
 * A figure that counts up once when it scrolls into view. The real value is always in
 * the page for screen readers; with reduced motion the digits never move.
 */
function CountUp({ value }: { value: number }) {
  const reduce = useReducedMotion();
  const ref = useRef<HTMLSpanElement>(null);
  const [shown, setShown] = useState(value);

  useEffect(() => {
    const node = ref.current;
    if (reduce || !node || typeof IntersectionObserver === "undefined") return;
    let frame = 0;
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry?.isIntersecting) return;
      observer.disconnect();
      const start = performance.now();
      const step = (now: number) => {
        const progress = Math.min(1, (now - start) / COUNT_MS);
        setShown(Math.round(value * (1 - (1 - progress) ** 3)));
        if (progress < 1) frame = requestAnimationFrame(step);
      };
      frame = requestAnimationFrame(step);
    });
    observer.observe(node);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [value, reduce]);

  return (
    <span ref={ref} className="home-figure__value">
      <span aria-hidden="true">{reduce ? value : shown}</span>
      <span className="visually-hidden">{value}</span>
    </span>
  );
}

/**
 * A figure whose list opens on hover, and stays open while the pointer moves into it.
 * A click, tap or Enter opens and pins it, so it works on phones and with a keyboard;
 * Escape or a click elsewhere closes it (WCAG 1.4.13).
 */
function FigureList({
  value,
  label,
  title,
  children,
}: {
  value: number;
  label: string;
  title: string;
  children: ReactNode;
}) {
  const titleId = useId();
  const [open, setOpen] = useState(false);
  const pinned = useRef(false);
  const closing = useRef(0);
  const show = () => {
    window.clearTimeout(closing.current);
    setOpen(true);
  };
  const hide = () => {
    window.clearTimeout(closing.current);
    closing.current = window.setTimeout(() => {
      if (!pinned.current) setOpen(false);
    }, CLOSE_MS);
  };
  useEffect(() => () => window.clearTimeout(closing.current), []);

  return (
    <Popover.Root
      open={open}
      onOpenChange={(next) => {
        if (next) return;
        pinned.current = false;
        setOpen(false);
      }}
    >
      <div
        className="home-figure"
        onPointerEnter={(event) => {
          if (event.pointerType !== "touch") show();
        }}
        onPointerLeave={(event) => {
          if (event.pointerType !== "touch") hide();
        }}
      >
        <Popover.Trigger asChild>
          <button
            type="button"
            className="home-figure__hit"
            onClick={(event) => {
              // Radix would toggle; a click on a list opened by hover pins it instead.
              event.preventDefault();
              if (!open) {
                pinned.current = true;
                show();
              } else if (!pinned.current) {
                pinned.current = true;
              } else {
                pinned.current = false;
                setOpen(false);
              }
            }}
          >
            <CountUp value={value} />{" "}
            <span className="home-figure__label">
              {label}
              <Icon name="chevronDown" size={14} />
            </span>
          </button>
        </Popover.Trigger>
        <Popover.Content
          className="home-figure__list"
          aria-labelledby={titleId}
          align="start"
          sideOffset={4}
          collisionPadding={16}
          onOpenAutoFocus={(event) => {
            // Opening by hover leaves focus where it is.
            if (!pinned.current) event.preventDefault();
          }}
        >
          <p id={titleId} className="home-figure__title">
            {title}
          </p>
          {children}
          <Link className="home-figure__all" to={PUBLIC_HOME}>
            Browse all research
          </Link>
        </Popover.Content>
      </div>
    </Popover.Root>
  );
}

/**
 * The homepage's key figures (RM-097, RM-114). "Published works" opens Browse research;
 * research areas and faculties open their lists, each row opening the search filtered
 * to it.
 */
export function KeyFigures({
  works,
  areas,
  organization,
}: {
  works: number;
  areas: readonly PublicCount[];
  organization: PublicOrganization;
}) {
  const sorted = [...areas].sort(
    (a, b) => b.count - a.count || a.name.localeCompare(b.name),
  );
  return (
    <section className="home-figures" aria-label="Key figures">
      <div className="home-wrap home-figures__list">
        <div className="home-figure">
          <Link className="home-figure__hit" to={PUBLIC_HOME}>
            <CountUp value={works} />{" "}
            <span className="home-figure__label">
              published works
              <Icon name="arrowRight" size={14} />
            </span>
          </Link>
        </div>
        <FigureList
          value={areas.length}
          label="research areas"
          title="Published works by research area"
        >
          <ul aria-label="Research areas">
            {sorted.map((area) => (
              <li key={area.name}>
                <CountRow to={publicSearchUrl({ area: area.name })} {...area} />
              </li>
            ))}
          </ul>
        </FigureList>
        <FigureList
          value={organization.faculties.length}
          label="faculties represented"
          title="Published works by faculty and department"
        >
          <ul aria-label="Faculties and departments">
            {organization.faculties.map((faculty) => (
              <li key={faculty.name}>
                <CountRow
                  to={publicSearchUrl({ faculty: faculty.name })}
                  {...faculty}
                />
                <ul aria-label={`Departments of ${faculty.name}`}>
                  {faculty.departments.map((department) => (
                    <li key={department.name} className="home-figure__sub">
                      <CountRow
                        to={publicSearchUrl({
                          faculty: faculty.name,
                          department: department.name,
                        })}
                        {...department}
                      />
                    </li>
                  ))}
                </ul>
              </li>
            ))}
            {organization.other_departments.length ? (
              <li>
                <p className="home-figure__group">Other departments</p>
                <ul aria-label="Other departments">
                  {organization.other_departments.map((department) => (
                    <li key={department.name} className="home-figure__sub">
                      <CountRow
                        to={publicSearchUrl({
                          department: department.name,
                          without_faculty: "true",
                        })}
                        {...department}
                      />
                    </li>
                  ))}
                </ul>
              </li>
            ) : null}
          </ul>
        </FigureList>
      </div>
    </section>
  );
}
