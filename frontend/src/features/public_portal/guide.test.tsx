import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { json, mockApi, problem, renderAt, signedOut } from "../../test/api";
import { GUIDE } from "../../test/guide";
import { GuideMarkdown } from "./GuideMarkdown";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("the user guide's Markdown (RM-118)", () => {
  it("renders paragraphs, lists, callouts and inline styles as elements", () => {
    const { container } = render(
      <GuideMarkdown
        markdown={
          "*For supervisors.*\n\n1. Open **Supervision**.\n2. Run `claude mcp add {mcp_endpoint}`.\n\n- One\n- Two\n\n> Advice only."
        }
        values={{ mcp_endpoint: "https://example.test/api/mcp" }}
      />,
    );
    expect(screen.getByText("For supervisors.").tagName).toBe("EM");
    expect(container.querySelectorAll("ol > li")).toHaveLength(2);
    expect(container.querySelectorAll("ul > li")).toHaveLength(2);
    expect(screen.getByText("Supervision").tagName).toBe("STRONG");
    expect(
      screen.getByText("claude mcp add https://example.test/api/mcp").tagName,
    ).toBe("CODE");
    expect(screen.getByText("Advice only.")).toHaveClass("reading__callout");
  });

  it("never turns guide text into HTML", () => {
    const { container } = render(
      <GuideMarkdown
        markdown={
          '<img src="x" onerror="alert(1)"> [link](javascript:alert(1))'
        }
      />,
    );
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("a")).toBeNull();
    expect(container.textContent).toContain("<img");
  });

  it("leaves unknown placeholders as they are", () => {
    render(<GuideMarkdown markdown="Address: {unknown}" />);
    expect(screen.getByText("Address: {unknown}")).toBeInTheDocument();
  });
});

describe("the /docs page (RM-118)", () => {
  it("offers to try again when the guide can't be loaded", async () => {
    mockApi({
      "GET /api/v1/me": signedOut,
      "GET /api/v1/guide": [
        () => problem(503, "unavailable", "Try again later."),
        () => json(200, GUIDE),
      ],
    });
    renderAt("/docs");
    expect(
      await screen.findByText(/couldn't be loaded|Try again later/),
    ).toBeInTheDocument();
  });

  it("goes to a linked section once the guide has loaded", async () => {
    const scrolled: string[] = [];
    vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(function (
      this: Element,
    ) {
      scrolled.push(this.id);
    });
    mockApi({ "GET /api/v1/me": signedOut });
    renderAt("/docs#supervisors");
    await screen.findByRole("heading", { name: GUIDE.sections[2].title });
    expect(scrolled).toEqual(["supervisors"]);
  });
});
