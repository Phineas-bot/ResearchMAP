import { useEffect, useRef, useState } from "react";

import { useReducedMotion } from "../../design/motion";

/** How long each research area stays before the next slides in. */
export const AREA_MS = 2600;
const OUT_MS = 450;
const LEAD = "Theses, projects and faculty research";

/**
 * "Theses, projects and faculty research on …", cycling through the published research
 * areas of every faculty (RM-114, approved on #127). There is no separate pause button:
 * the words are the control. They stop while the pointer is over them, and a click or
 * Enter stops them until the next one. Screen readers
 * hear one fixed sentence. With reduced motion, or a single area, the words stay still;
 * with no published areas there is no line.
 */
export function ChangingAreas({ areas }: { areas: readonly string[] }) {
  const reduce = useReducedMotion();
  const position = useRef(0);
  const [index, setIndex] = useState(0);
  const [leaving, setLeaving] = useState<string | null>(null);
  const [hovering, setHovering] = useState(false);
  const [stopped, setStopped] = useState(false);
  const cycles = areas.length > 1 && !reduce;
  const moving = cycles && !stopped && !hovering;

  useEffect(() => {
    if (!moving) return;
    const timer = window.setInterval(() => {
      const current = position.current % areas.length;
      position.current = (current + 1) % areas.length;
      setLeaving(areas[current] ?? null);
      setIndex(position.current);
    }, AREA_MS);
    return () => window.clearInterval(timer);
  }, [moving, areas]);

  useEffect(() => {
    if (leaving === null) return;
    const timer = window.setTimeout(() => setLeaving(null), OUT_MS);
    return () => window.clearTimeout(timer);
  }, [leaving]);

  // Without published areas the line would only repeat the introduction.
  if (areas.length === 0) return null;
  const area = areas[index % areas.length] ?? areas[0];
  const words = (
    <>
      {leaving ? (
        <span
          key={`out-${leaving}`}
          className="changing__word changing__word--out"
        >
          {leaving}
        </span>
      ) : null}
      <span
        key={`in-${area}`}
        className={
          cycles && leaving
            ? "changing__word changing__word--in"
            : "changing__word"
        }
      >
        {area}
      </span>
    </>
  );

  return (
    <p className="home-hero__lede">
      <span className="visually-hidden">
        {LEAD} in{" "}
        {areas.length === 1
          ? "1 research area"
          : `${areas.length} research areas`}
        .
      </span>
      <span aria-hidden="true">{LEAD} on</span>{" "}
      {cycles ? (
        <button
          type="button"
          className={stopped ? "changing changing--stopped" : "changing"}
          aria-label={
            stopped
              ? "Resume the changing research areas"
              : "Pause the changing research areas"
          }
          title={stopped ? "Click to resume" : "Click to pause"}
          onClick={() => setStopped((value) => !value)}
          onPointerEnter={() => setHovering(true)}
          onPointerLeave={() => setHovering(false)}
        >
          <span className="changing__words" aria-hidden="true">
            {words}
          </span>
        </button>
      ) : (
        <span className="changing" aria-hidden="true">
          <span className="changing__words">{words}</span>
        </span>
      )}
    </p>
  );
}
