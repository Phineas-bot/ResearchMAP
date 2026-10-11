import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { json, me, mockApi, readiness, renderAt, signedOut } from "../test/api";
import { institutionFromEnv } from "./institution";

const accent = () =>
  document.documentElement.style.getPropertyValue("--color-accent-base");

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("institution override", () => {
  it("reads the slot from build settings and ignores blanks", () => {
    expect(
      institutionFromEnv({
        VITE_INSTITUTION_NAME: " University of Testland ",
        VITE_INSTITUTION_LOGO_URL: "",
        VITE_INSTITUTION_ACCENT: "#8b333f",
      }),
    ).toEqual({
      name: "University of Testland",
      logoUrl: null,
      accent: "#8b333f",
    });
  });

  it("brands the shell with the logo, name and accent", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/proposals": () =>
        json(200, { items: [], page: 1, page_size: 100, total: 0 }),
      "GET /api/v1/system/readiness": readiness,
    });

    const view = renderAt("/", {
      institution: {
        name: "University of Testland",
        logoUrl: "/institution/logo.svg",
        accent: "#8b333f",
      },
    });

    const banner = await screen.findByRole("banner");
    expect(
      within(banner).getByRole("img", { name: "University of Testland" }),
    ).toHaveAttribute("src", "/institution/logo.svg");
    expect(
      within(banner).getByRole("link", { name: "ResearchMAP" }),
    ).toBeInTheDocument();
    expect(accent()).toBe("#8b333f");

    view.unmount();
    expect(accent()).toBe("");
  });

  it("shows the institution name when there is no logo", async () => {
    mockApi({ "GET /api/v1/me": signedOut });

    renderAt("/sign-in", {
      institution: {
        name: "University of Testland",
        logoUrl: null,
        accent: null,
      },
    });

    const banner = await screen.findByRole("banner");
    expect(
      within(banner).getByText("University of Testland"),
    ).toBeInTheDocument();
    expect(accent()).toBe("");
  });

  it("keeps the default accent when the override would be unreadable", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    mockApi({ "GET /api/v1/me": signedOut });

    renderAt("/sign-in", {
      institution: { name: null, logoUrl: null, accent: "#f5c518" },
    });

    await screen.findByRole("heading", { name: "Sign in" });
    expect(accent()).toBe("");
    expect(warn).toHaveBeenCalledWith(
      expect.stringContaining("Ignoring the institution accent #f5c518"),
    );
  });
});
