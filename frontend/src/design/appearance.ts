import { useSyncExternalStore } from "react";

/**
 * System, Light or Dark (RM-109). The choice is remembered in this browser only.
 * index.html applies it before the first paint with the same rule; this module keeps
 * it applied afterwards, including when the device switches between light and dark.
 */
export type Appearance = "system" | "light" | "dark";
export type Theme = "light" | "dark";

export const APPEARANCE_KEY = "researchmap.appearance";

export const APPEARANCES: readonly { value: Appearance; label: string }[] = [
  { value: "system", label: "System" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

function isAppearance(value: unknown): value is Appearance {
  return value === "system" || value === "light" || value === "dark";
}

function stored(): Appearance {
  try {
    const value = window.localStorage.getItem(APPEARANCE_KEY);
    return isAppearance(value) ? value : "system";
  } catch {
    // Storage can be blocked; the device setting still applies.
    return "system";
  }
}

function darkQuery(): MediaQueryList | null {
  return typeof window.matchMedia === "function"
    ? window.matchMedia("(prefers-color-scheme: dark)")
    : null;
}

export function themeFor(appearance: Appearance, prefersDark: boolean): Theme {
  if (appearance === "system") return prefersDark ? "dark" : "light";
  return appearance;
}

let current: Appearance = stored();
const listeners = new Set<() => void>();

function apply() {
  document.documentElement.dataset.theme = themeFor(
    current,
    darkQuery()?.matches ?? false,
  );
}

export function setAppearance(next: Appearance) {
  current = next;
  try {
    if (next === "system") window.localStorage.removeItem(APPEARANCE_KEY);
    else window.localStorage.setItem(APPEARANCE_KEY, next);
  } catch {
    // Not remembered, but still applied for this visit.
  }
  apply();
  for (const listener of listeners) listener();
}

/** Applies the remembered choice and follows the device while it is System. */
export function startAppearance() {
  current = stored();
  apply();
  darkQuery()?.addEventListener("change", () => {
    if (current === "system") apply();
  });
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useAppearance(): [Appearance, (next: Appearance) => void] {
  const value = useSyncExternalStore(subscribe, () => current);
  return [value, setAppearance];
}
