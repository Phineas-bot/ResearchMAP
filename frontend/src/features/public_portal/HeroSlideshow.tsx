import { useEffect, useState } from "react";

import { useReducedMotion } from "../../design/motion";
import { cx } from "../../ui/cx";
import type { HeroPhoto } from "./site";

/** How long each photo stays before the next fades in. */
export const SLIDE_MS = 5000;

/**
 * The homepage hero's photos (RM-114, approved on #127). The first fills the space; the
 * others are framed at their own size over a blurred copy, so small photos stay sharp.
 * It moves on every five seconds, pauses while the pointer is over it, and stops once a
 * dot is used. With reduced motion it stays on the first photo.
 */
export function HeroSlideshow({
  photos,
  label,
}: {
  photos: readonly HeroPhoto[];
  label: string;
}) {
  const reduce = useReducedMotion();
  const [current, setCurrent] = useState(0);
  const [hovering, setHovering] = useState(false);
  const [stopped, setStopped] = useState(false);
  const moving = photos.length > 1 && !reduce && !stopped && !hovering;

  useEffect(() => {
    if (!moving) return;
    const timer = window.setInterval(
      () => setCurrent((index) => (index + 1) % photos.length),
      SLIDE_MS,
    );
    return () => window.clearInterval(timer);
  }, [moving, photos.length]);

  if (photos.length === 0) return null;
  return (
    <div className="hero-slides">
      <div
        className="hero-slides__frame"
        role="group"
        aria-label={label}
        onPointerEnter={() => setHovering(true)}
        onPointerLeave={() => setHovering(false)}
      >
        {photos.map((photo, index) => (
          <div
            key={photo.src}
            className={cx(
              "hero-slide",
              index === 0 && "hero-slide--fill",
              index === current && "hero-slide--current",
            )}
            aria-hidden={index === current ? undefined : true}
          >
            {index === 0 ? (
              <img
                src={photo.src}
                alt={photo.alt}
                fetchPriority="high"
                decoding="async"
              />
            ) : (
              <>
                <div
                  className="hero-slide__blur"
                  aria-hidden="true"
                  style={{ backgroundImage: `url("${photo.src}")` }}
                />
                <div className="hero-slide__photo">
                  <img
                    src={photo.src}
                    alt={photo.alt}
                    loading="lazy"
                    decoding="async"
                  />
                </div>
              </>
            )}
          </div>
        ))}
      </div>
      {photos.length > 1 ? (
        <div
          className="hero-slides__dots"
          role="group"
          aria-label="Choose a photo"
        >
          {photos.map((photo, index) => (
            <button
              key={photo.src}
              type="button"
              className="hero-slides__dot"
              aria-label={`Photo ${index + 1} of ${photos.length}`}
              aria-current={index === current ? "true" : undefined}
              onClick={() => {
                setStopped(true);
                setCurrent(index);
              }}
            />
          ))}
        </div>
      ) : null}
    </div>
  );
}
