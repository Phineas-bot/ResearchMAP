import { type ReactNode, useLayoutEffect } from "react";

import { type Institution, InstitutionContext } from "./institution";
import { accentProblems } from "./tokens";

/** Supplies the institution slot and applies its accent to every token that derives from it. */
export function InstitutionProvider({
  value,
  children,
}: {
  value: Institution;
  children: ReactNode;
}) {
  useLayoutEffect(() => {
    if (!value.accent) return;
    const problems = accentProblems(value.accent);
    if (problems.length > 0) {
      console.warn(
        `Ignoring the institution accent ${value.accent}. ${problems.join(" ")}`,
      );
      return;
    }
    const root = document.documentElement;
    // Both themes derive their accent tokens from the base (RM-109).
    root.style.setProperty("--color-accent-base", value.accent);
    return () => {
      root.style.removeProperty("--color-accent-base");
    };
  }, [value.accent]);

  return (
    <InstitutionContext.Provider value={value}>
      {children}
    </InstitutionContext.Provider>
  );
}
