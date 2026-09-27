/** WCAG 2.2 contrast helpers for hex colours (#rgb or #rrggbb). */
export type Rgb = readonly [number, number, number];

export function parseHex(value: string): Rgb | null {
  const match = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(value.trim());
  if (!match) return null;
  const digits =
    match[1].length === 3
      ? [...match[1]].map((digit) => digit + digit).join("")
      : match[1];
  return [0, 2, 4].map((start) =>
    Number.parseInt(digits.slice(start, start + 2), 16),
  ) as unknown as Rgb;
}

function toHex(rgb: Rgb): string {
  return `#${rgb.map((part) => Math.round(part).toString(16).padStart(2, "0")).join("")}`;
}

function linear(channel: number): number {
  const value = channel / 255;
  return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
}

export function relativeLuminance([red, green, blue]: Rgb): number {
  return 0.2126 * linear(red) + 0.7152 * linear(green) + 0.0722 * linear(blue);
}

export function contrastRatio(first: string, second: string): number {
  const a = parseHex(first);
  const b = parseHex(second);
  if (!a || !b) {
    throw new Error(`Not a hex colour: ${a ? second : first}`);
  }
  const [lighter, darker] = [relativeLuminance(a), relativeLuminance(b)].sort(
    (x, y) => y - x,
  );
  return (lighter + 0.05) / (darker + 0.05);
}

/** Matches CSS `color-mix(in srgb, first weight%, second)`. */
export function mixHex(first: string, second: string, weight: number): string {
  const a = parseHex(first);
  const b = parseHex(second);
  if (!a || !b) {
    throw new Error(`Not a hex colour: ${a ? second : first}`);
  }
  return toHex(
    [0, 1, 2].map((i) => a[i] * weight + b[i] * (1 - weight)) as unknown as Rgb,
  );
}

export const AA_TEXT = 4.5;
export const AA_NON_TEXT = 3;
