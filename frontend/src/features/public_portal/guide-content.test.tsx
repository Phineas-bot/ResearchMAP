/// <reference types="node" />
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { GuideMarkdown } from "./GuideMarkdown";

// The real guide the API serves, read from the backend.
const GUIDE_FILE = resolve(
  process.cwd(),
  "../backend/app/system/guide/user-guide.md",
);

function sections(): { id: string; markdown: string }[] {
  return readFileSync(GUIDE_FILE, "utf-8")
    .replace(/\r\n/g, "\n")
    .split(/\n(?=## )/)
    .slice(1)
    .map((chunk: string) => {
      const [heading, ...body] = chunk.split("\n");
      const id = /\{#([a-z0-9-]+)\}/.exec(heading)?.[1] ?? "";
      return { id, markdown: body.join("\n").trim() };
    });
}

afterEach(cleanup);

describe("the real user guide (RM-118)", () => {
  it("renders every section without list lines swallowed into paragraphs", () => {
    const all = sections();
    expect(all.length).toBeGreaterThanOrEqual(10);
    for (const section of all) {
      const { container } = render(
        <GuideMarkdown
          markdown={section.markdown}
          values={{ mcp_endpoint: "https://example.test/api/mcp" }}
        />,
      );
      expect(container.children.length, section.id).toBeGreaterThan(0);
      for (const paragraph of container.querySelectorAll("p")) {
        expect(paragraph.textContent ?? "", section.id).not.toMatch(
          /(^|\s)(\d+\.|-) \S.*\s(\d+\.|-) \S/,
        );
      }
      expect(container.textContent ?? "", section.id).not.toContain("**");
      cleanup();
    }
  });
});
