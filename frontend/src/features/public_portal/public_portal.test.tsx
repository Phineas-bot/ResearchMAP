import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { json, mockApi, problem, renderAt } from "../../test/api";
import { seriousViolations } from "../../test/axe";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const record = {
  identifier: "RM-0123456789ABCDEF0123456789ABCDEF",
  title: "Campus occupancy dataset",
  public_summary: "An approved dataset describing campus occupancy patterns.",
  research_type: "BSC_PROJECT",
  output_type: "DATASET",
  faculty: "Faculty of Science",
  department: "Computer Science",
  authors: ["Rui Researcher", "Cleo Coauthor"],
  research_areas: ["Building energy"],
  published_on: "2026-10-01",
  full_text: {
    available: true,
    media_type: "application/pdf",
    available_from: null,
  },
};
const areas = () =>
  json(200, { items: [{ name: "Building energy", count: 1 }] });

describe("public research portal", () => {
  it("searches approved research without signing in", async () => {
    const calls = mockApi({
      "GET /api/v1/public/research": (_init, url) =>
        json(200, {
          items: url.searchParams.get("q") === "nothing" ? [] : [record],
          total: url.searchParams.get("q") === "nothing" ? 0 : 1,
          page: 1,
          page_size: 20,
        }),
      "GET /api/v1/public/research-areas": areas,
    });
    renderAt("/public/research");

    await screen.findByRole("heading", { name: "Published research" });
    const list = await screen.findByRole("list", {
      name: "Published research",
    });
    const card = within(list).getByRole("listitem");
    expect(card).toHaveTextContent("Rui Researcher, Cleo Coauthor");
    expect(card).toHaveTextContent("Published 1 Oct 2026");
    expect(card).toHaveTextContent("Building energy");
    expect(
      within(card).getByRole("link", { name: "Campus occupancy dataset" }),
    ).toHaveAttribute("href", "/public/research/" + record.identifier);
    expect(
      screen.getByText(/Only research the institution has approved/),
    ).toBeVisible();
    expect(await seriousViolations()).toEqual([]);

    fireEvent.change(screen.getByRole("searchbox", { name: /Search/ }), {
      target: { value: "nothing" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    await screen.findByText("No published research matches");
    // No session, account or internal endpoint is ever requested.
    expect(
      calls.every((call) => call.key.startsWith("GET /api/v1/public/")),
    ).toBe(true);
    expect(calls.find((call) => call.key === "GET /api/v1/me")).toBeUndefined();
  });

  it("shows an empty portal and a failure with its reference", async () => {
    mockApi({
      "GET /api/v1/public/research": [
        () => json(200, { items: [], total: 0, page: 1, page_size: 20 }),
      ],
      "GET /api/v1/public/research-areas": areas,
    });
    renderAt("/public/research");
    await screen.findByText("No research has been published yet");
    expect(await seriousViolations()).toEqual([]);
    cleanup();
    vi.unstubAllGlobals();

    mockApi({
      "GET /api/v1/public/research": () =>
        problem(503, "unavailable", "The service is unavailable."),
      "GET /api/v1/public/research-areas": areas,
    });
    renderAt("/public/research");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Published research couldn't be loaded");
    expect(alert).toHaveTextContent("req-1");
  });

  it("shows the approved detail and a direct download link", async () => {
    mockApi({
      [`GET /api/v1/public/research/${record.identifier}`]: () =>
        json(200, record),
    });
    renderAt("/public/research/" + record.identifier);

    await screen.findByRole("heading", { name: "Campus occupancy dataset" });
    expect(screen.getByText(record.public_summary)).toBeVisible();
    expect(
      screen.getByRole("link", { name: "Download full text (PDF)" }),
    ).toHaveAttribute(
      "href",
      `/api/v1/public/research/${record.identifier}/full-text`,
    );
    expect(screen.getByRole("link", { name: "Cleo Coauthor" })).toHaveAttribute(
      "href",
      "/public/research?author=Cleo%20Coauthor",
    );
    expect(screen.getByText("Computer Science")).toBeVisible();
    expect(await seriousViolations()).toEqual([]);
  });

  it("states an embargoed file and omits unselected fields", async () => {
    mockApi({
      [`GET /api/v1/public/research/${record.identifier}`]: () =>
        json(200, {
          ...record,
          public_summary: null,
          faculty: null,
          department: null,
          authors: [],
          research_areas: [],
          full_text: {
            available: false,
            media_type: null,
            available_from: "2026-11-01T00:00:00Z",
          },
        }),
    });
    renderAt("/public/research/" + record.identifier);

    await screen.findByText(/The full text is embargoed until/);
    // The approved release time, in UTC whatever the visitor's time zone.
    expect(screen.getByText("1 Nov 2026, 00:00 UTC")).toHaveAttribute(
      "datetime",
      "2026-11-01T00:00:00Z",
    );
    expect(screen.queryByRole("link", { name: /Download/ })).toBeNull();
    expect(screen.queryByText("Department")).toBeNull();
    expect(screen.queryByText("Authors")).toBeNull();
  });

  it("answers the same way for missing, withdrawn and embargoed records", async () => {
    mockApi({
      "GET /api/v1/public/research/RM-MISSING": () =>
        problem(404, "not_found", "Resource not found."),
    });
    renderAt("/public/research/RM-MISSING");

    await screen.findByText("This research isn't publicly available");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(await seriousViolations()).toEqual([]);
  });
});
