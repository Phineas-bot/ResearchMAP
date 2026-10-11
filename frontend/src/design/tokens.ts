import { AA_TEXT, contrastRatio, mixHex, parseHex } from "./contrast";
import tokensCss from "./tokens.css?raw";

export type Tokens = Readonly<Record<string, string>>;

const DARK_SELECTOR = ':root[data-theme="dark"]';

/**
 * Reads the custom properties declared in the first block for `selector` in
 * tokens.css: the light `:root` block by default.
 */
export function parseTokens(css: string, selector = ":root"): Tokens {
  const escaped = selector.replace(/[[\]"]/g, "\\$&");
  const block = new RegExp(`${escaped}\\s*\\{([\\s\\S]*?)\\n\\}`);
  const root = block.exec(css)?.[1] ?? "";
  const declarations = root.replace(/\/\*[\s\S]*?\*\//g, "");
  const tokens: Record<string, string> = {};
  for (const [, name, value] of declarations.matchAll(
    /(--[a-z0-9-]+)\s*:\s*([^;]+);/gi,
  )) {
    tokens[name] = value.replace(/\s+/g, " ").trim();
  }
  return tokens;
}

export const TOKENS: Tokens = parseTokens(tokensCss);

/** The light tokens with the dark theme's redefinitions on top (RM-109). */
export const DARK_TOKENS: Tokens = {
  ...TOKENS,
  ...parseTokens(tokensCss, DARK_SELECTOR),
};

export const THEMES = { light: TOKENS, dark: DARK_TOKENS } as const;

/**
 * Resolves a colour token to hex, following `var()` references and the
 * `color-mix(in srgb, …)` form tokens.css uses for derived accent tones.
 */
export function resolveColor(
  name: string,
  tokens: Tokens = TOKENS,
  overrides: Tokens = {},
): string {
  const all: Tokens = { ...tokens, ...overrides };
  const resolve = (value: string | undefined, depth: number): string => {
    if (value === undefined || depth > 8) {
      throw new Error(`Cannot resolve colour token ${name}`);
    }
    const trimmed = value.trim();
    const reference = /^var\((--[a-z0-9-]+)\)$/i.exec(trimmed);
    if (reference) return resolve(all[reference[1]], depth + 1);
    const mix =
      /^color-mix\(\s*in srgb\s*,\s*(.+?)\s+(\d+(?:\.\d+)?)%\s*,\s*(.+?)\s*\)$/i.exec(
        trimmed,
      );
    if (mix) {
      return mixHex(
        resolve(mix[1], depth + 1),
        resolve(mix[3], depth + 1),
        Number(mix[2]) / 100,
      );
    }
    return trimmed;
  };
  return resolve(all[name], 0);
}

/** Where the accent carries text or meaning; each pairing must reach AA. */
export const ACCENT_PAIRS: readonly (readonly [string, string, string])[] = [
  ["--color-accent-contrast", "--color-accent", "text on primary buttons"],
  ["--color-accent", "--color-surface", "links and focus on surfaces"],
  ["--color-accent", "--color-page", "links and focus on the page"],
  ["--color-accent", "--color-sunken", "links on sunken panels"],
  ["--color-accent", "--color-accent-soft", "selected and highlighted items"],
];

/**
 * Explains why an institution accent cannot be used; empty when it can. The accent
 * must work in both themes, because the dark accent derives from it.
 */
export function accentProblems(
  accent: string,
  themes: Readonly<Record<string, Tokens>> = THEMES,
): string[] {
  if (!parseHex(accent)) {
    return ["Use a hex colour such as #0c6785."];
  }
  const overrides = { "--color-accent-base": accent };
  return Object.entries(themes).flatMap(([theme, tokens]) =>
    ACCENT_PAIRS.flatMap(([foreground, background, use]) => {
      const ratio = contrastRatio(
        resolveColor(foreground, tokens, overrides),
        resolveColor(background, tokens, overrides),
      );
      return ratio >= AA_TEXT
        ? []
        : [
            `In the ${theme} theme, contrast for ${use} is ${ratio.toFixed(2)}:1; it must be at least ${AA_TEXT}:1.`,
          ];
    }),
  );
}
