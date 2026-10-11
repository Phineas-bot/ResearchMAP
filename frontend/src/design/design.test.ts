import { describe, expect, it } from "vitest";

import { AA_NON_TEXT, AA_TEXT, contrastRatio, mixHex } from "./contrast";
import {
  accentProblems,
  DARK_TOKENS,
  parseTokens,
  resolveColor,
  THEMES,
  TOKENS,
} from "./tokens";
import tokensCss from "./tokens.css?raw";

const stylesheets = import.meta.glob<string>("/src/**/*.css", {
  query: "?raw",
  import: "default",
  eager: true,
});
const components = import.meta.glob<string>(
  ["/src/**/*.tsx", "!/src/**/*.test.tsx"],
  { query: "?raw", import: "default", eager: true },
);

const SURFACES = ["--color-page", "--color-surface", "--color-sunken"];
const STATUSES = [
  "draft",
  "submitted",
  "review",
  "revision",
  "approved",
  "rejected",
];
const FEEDBACK = ["error", "warning", "success", "info"];

/** Every text colour drawn on each background it is used on. */
const TEXT_PAIRS: [string, string][] = [
  ...["--color-text", "--color-text-body", "--color-text-muted"].flatMap(
    (text) => SURFACES.map((surface): [string, string] => [text, surface]),
  ),
  ["--color-inverse-text", "--color-inverse-fill"],
  ["--color-text", "--color-accent-soft"],
  ["--color-accent-contrast", "--color-accent"],
  ["--color-accent-contrast", "--color-accent-strong"],
  ...SURFACES.map((surface): [string, string] => ["--color-accent", surface]),
  ["--color-accent", "--color-accent-soft"],
  ...STATUSES.map((status): [string, string] => [
    `--status-${status}-text`,
    `--status-${status}-fill`,
  ]),
  ...FEEDBACK.flatMap((tone): [string, string][] => [
    [`--color-${tone}-text`, `--color-${tone}-fill`],
    ["--color-text", `--color-${tone}-fill`],
    ["--color-text-body", `--color-${tone}-fill`],
  ]),
  ["--color-error-text", "--color-surface"],
  ["--color-advisory-text", "--color-advisory-fill"],
  ["--color-text", "--color-advisory-fill"],
  ["--color-text-muted", "--color-advisory-fill"],
  ["--color-warning-text", "--color-advisory-fill"],
];

/** Input borders, focus indicators and selected-state fills (WCAG 1.4.11). */
const NON_TEXT_PAIRS: [string, string][] = [
  ...SURFACES.map((surface): [string, string] => [
    "--color-input-border",
    surface,
  ]),
  ...SURFACES.map((surface): [string, string] => ["--color-focus", surface]),
  ["--color-focus", "--color-accent-soft"],
  ["--color-error-text", "--color-surface"],
  ["--color-inverse-fill", "--color-surface"],
];

const THEME_NAMES = Object.keys(THEMES) as (keyof typeof THEMES)[];

describe("Ledger tokens", () => {
  it("reads the token file", () => {
    expect(tokensCss.length).toBeGreaterThan(0);
    expect(TOKENS["--color-page"]).toBe("#f9f8f3");
    expect(resolveColor("--color-inverse-fill")).toBe("#10223c");
  });

  it("reads the dark theme over the light one", () => {
    expect(DARK_TOKENS["--color-page"]).toBe("#111821");
    expect(resolveColor("--color-inverse-fill", DARK_TOKENS)).toBe("#e8edf3");
    expect(resolveColor("--color-error-fill", DARK_TOKENS)).toBe("#321819");
    // Type, space and shape are shared.
    expect(DARK_TOKENS["--text-sm"]).toBe(TOKENS["--text-sm"]);
  });

  describe.each(THEME_NAMES)("%s theme", (theme) => {
    const tokens = THEMES[theme];

    it.each(TEXT_PAIRS)(
      "%s on %s meets AA for text",
      (foreground, background) => {
        expect(
          contrastRatio(
            resolveColor(foreground, tokens),
            resolveColor(background, tokens),
          ),
        ).toBeGreaterThanOrEqual(AA_TEXT);
      },
    );

    it.each(NON_TEXT_PAIRS)(
      "%s against %s meets AA for controls",
      (foreground, background) => {
        expect(
          contrastRatio(
            resolveColor(foreground, tokens),
            resolveColor(background, tokens),
          ),
        ).toBeGreaterThanOrEqual(AA_NON_TEXT);
      },
    );
  });

  it("gives every literal light colour a dark value", () => {
    const dark = parseTokens(tokensCss, ':root[data-theme="dark"]');
    const literal = Object.entries(TOKENS)
      .filter(([name]) => /^--(color|status)-/.test(name))
      .filter(([, value]) => !/^(var|color-mix)\(/.test(value))
      .map(([name]) => name)
      // The institution's accent is the one input both themes derive from.
      .filter((name) => name !== "--color-accent-base");
    expect(literal.filter((name) => !(name in dark))).toEqual([]);
  });

  it("derives the dark accent halfway to white", () => {
    expect(resolveColor("--color-accent", DARK_TOKENS)).toBe(
      mixHex("#0c6785", "#ffffff", 0.5),
    );
    expect(
      resolveColor("--color-accent", DARK_TOKENS, {
        "--color-accent-base": "#8b333f",
      }),
    ).toBe(mixHex("#8b333f", "#ffffff", 0.5));
  });

  it("derives accent tones the way CSS color-mix does", () => {
    expect(mixHex("#000000", "#ffffff", 0.5)).toBe("#808080");
    expect(resolveColor("--color-accent-soft")).toBe(
      mixHex("#0c6785", "#fefdfb", 0.12),
    );
  });

  it("keeps a dark theme possible by giving every colour a semantic name", () => {
    const parsed = parseTokens(tokensCss);
    const colourTokens = Object.keys(parsed).filter((name) =>
      /^--(color|status)-/.test(name),
    );
    expect(colourTokens.length).toBeGreaterThan(40);
    expect(Object.keys(parsed)).toContain("--color-focus");
  });
});

describe("institution accent", () => {
  it("accepts a dark accent that keeps every pairing readable", () => {
    expect(accentProblems("#8b333f")).toEqual([]);
    expect(accentProblems("#3860ac")).toEqual([]);
  });

  it("rejects an accent that would make links or buttons unreadable", () => {
    expect(accentProblems("#f5c518").length).toBeGreaterThan(0);
    // Black reads on light surfaces, but mixed for dark it is too close to its own
    // soft fill, so it is refused for both themes.
    expect(accentProblems("#000000", { light: TOKENS })).toEqual([]);
    const problems = accentProblems("#000000");
    expect(problems.length).toBeGreaterThan(0);
    expect(problems.every((line) => line.startsWith("In the dark theme"))).toBe(
      true,
    );
    expect(accentProblems("teal")).toEqual([
      "Use a hex colour such as #0c6785.",
    ]);
  });
});

const RAW_COLOUR =
  /#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(/i;
const NAMED_COLOUR =
  /\b(?:white|black|red|green|blue|gray|grey|silver|maroon|purple|fuchsia|lime|olive|yellow|navy|teal|aqua|orange|pink|brown|gold|indigo|violet|crimson|coral|salmon|tomato|beige|ivory|khaki|lavender|linen|snow|wheat)\b/i;
const COLOUR_PROPERTY =
  /(?:^|[\s;{])((?:background|border|outline|box-shadow|text-decoration|caret|accent|column-rule|fill|stroke)[a-z-]*|color)\s*:\s*([^;{}]+);/gi;

function rawColours(css: string): string[] {
  const code = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const found: string[] = [];
  for (const [, value] of code.matchAll(/:\s*([^;{}]+);/g)) {
    if (RAW_COLOUR.test(value)) found.push(value.trim());
  }
  for (const [, property, value] of code.matchAll(COLOUR_PROPERTY)) {
    if (NAMED_COLOUR.test(value)) found.push(`${property}: ${value.trim()}`);
  }
  return found;
}

describe("colour discipline", () => {
  it("finds the stylesheets and components to check", () => {
    expect(Object.keys(stylesheets).length).toBeGreaterThan(4);
    expect(Object.keys(components).length).toBeGreaterThan(10);
    for (const source of Object.values(stylesheets)) {
      expect(source.length).toBeGreaterThan(0);
    }
  });

  it("keeps raw colour values out of every stylesheet except the tokens", () => {
    const offenders = Object.entries(stylesheets)
      .filter(([path]) => !path.endsWith("/design/tokens.css"))
      .flatMap(([path, css]) =>
        rawColours(css).map((value) => `${path}: ${value}`),
      );
    expect(offenders).toEqual([]);
  });

  it("keeps raw colour values out of component markup", () => {
    const offenders = Object.entries(components).flatMap(([path, source]) => {
      const styles = [...source.matchAll(/style=\{\{([\s\S]*?)\}\}/g)].map(
        ([, body]) => body,
      );
      const attributes = [
        ...source.matchAll(/\b(?:fill|stroke|color)="([^"]*)"/g),
      ].map(([, value]) => value);
      return [...styles, ...attributes]
        .filter((value) => RAW_COLOUR.test(value) || NAMED_COLOUR.test(value))
        .map((value) => `${path}: ${value}`);
    });
    expect(offenders).toEqual([]);
  });

  it("detects the colour values it is meant to reject", () => {
    expect(rawColours(".a { color: #fff; }")).toHaveLength(1);
    expect(rawColours(".a { background: rgb(0 0 0); }")).toHaveLength(1);
    expect(rawColours(".a { border-color: white; }")).toHaveLength(1);
    expect(
      rawColours(
        ".a { color: var(--color-text); outline: 2px solid transparent; }",
      ),
    ).toEqual([]);
  });
});

/** Font families, text sizes and corner radii come from tokens too. */
const TYPE_AND_SHAPE =
  /(?:^|[\s;{])(font-family|font-size|font|border(?:-[a-z]+)*-radius)\s*:\s*([^;{}]+);/gi;
const INLINE_TYPE_AND_SHAPE =
  /\b(fontFamily|fontSize|font|border\w*Radius)\s*:\s*([^,}]+)/g;
const TOKEN_VALUE = /^var\(--[\w-]+\)$/;
const ALLOWED_KEYWORDS = new Set([
  "inherit",
  "initial",
  "unset",
  "revert",
  "0",
]);

function rawTypeAndShape(css: string): string[] {
  const code = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const found: string[] = [];
  for (const [, property, raw] of code.matchAll(TYPE_AND_SHAPE)) {
    const value = raw.trim();
    const allowed =
      TOKEN_VALUE.test(value) ||
      ALLOWED_KEYWORDS.has(value) ||
      // Circles, such as the account avatar.
      (property.endsWith("radius") && value === "50%");
    if (!allowed) found.push(`${property}: ${value}`);
  }
  return found;
}

/** The same rule for inline `style={{ ... }}` objects in components. */
function rawInlineTypeAndShape(source: string): string[] {
  return [...source.matchAll(/style=\{\{([\s\S]*?)\}\}/g)].flatMap(([, body]) =>
    [...body.matchAll(INLINE_TYPE_AND_SHAPE)]
      .filter(
        ([, , value]) => !/^["'`]var\(--[\w-]+\)["'`]$/.test(value.trim()),
      )
      .map(([, property, value]) => `${property}: ${value.trim()}`),
  );
}

describe("type and shape discipline", () => {
  it("keeps font families, text sizes and radii on tokens in stylesheets", () => {
    const offenders = Object.entries(stylesheets)
      // The token file defines the values; fonts.css declares the font faces.
      .filter(([path]) => !/\/design\/(tokens|fonts)\.css$/.test(path))
      .flatMap(([path, css]) =>
        rawTypeAndShape(css).map((value) => `${path}: ${value}`),
      );
    expect(offenders).toEqual([]);
  });

  it("keeps them on tokens in component markup", () => {
    const offenders = Object.entries(components).flatMap(([path, source]) =>
      rawInlineTypeAndShape(source).map((value) => `${path}: ${value}`),
    );
    expect(offenders).toEqual([]);
  });

  it("detects the values it is meant to reject", () => {
    expect(rawTypeAndShape(".a { font-size: 13px; }")).toEqual([
      "font-size: 13px",
    ]);
    expect(rawTypeAndShape(".a { border-radius: 8px; }")).toEqual([
      "border-radius: 8px",
    ]);
    expect(
      rawTypeAndShape('.a { font-family: "Inter", sans-serif; }'),
    ).toHaveLength(1);
    expect(rawTypeAndShape(".a { font: 600 14px/1.2 Inter; }")).toHaveLength(1);
    expect(rawTypeAndShape(".a { border-top-left-radius: 2px; }")).toHaveLength(
      1,
    );
    expect(
      rawTypeAndShape(
        ".a { font-size: var(--text-sm); border-radius: 50%; font: inherit; font-weight: 600; }",
      ),
    ).toEqual([]);
    expect(rawInlineTypeAndShape("<p style={{ fontSize: 13 }} />")).toEqual([
      "fontSize: 13",
    ]);
    expect(
      rawInlineTypeAndShape('<p style={{ borderRadius: "8px" }} />'),
    ).toHaveLength(1);
    expect(
      rawInlineTypeAndShape('<p style={{ fontSize: "var(--text-sm)" }} />'),
    ).toEqual([]);
  });
});
