import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { NO_INSTITUTION } from "../../design/institution";
import { json, mockApi, renderAt, signedOut } from "../../test/api";
import { seriousViolations } from "../../test/axe";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

const ICT = { ...NO_INSTITUTION, name: "The ICT University" };

function contacts() {
  vi.stubEnv("VITE_PUBLIC_CONTACT_EMAIL", "admin@ictuniversity.edu.cm");
  vi.stubEnv("VITE_PUBLIC_CONTACT_PHONE", "+237 678 76 40 37");
  vi.stubEnv(
    "VITE_PUBLIC_CONTACT_ADDRESS",
    "1 Avenue Dispensaire Messassi, Zoatoupsi | Yaoundé, Cameroon | P.O. Box 526",
  );
}

function publicApi() {
  mockApi({
    "GET /api/v1/me": signedOut,
    "GET /api/v1/public/research": () =>
      json(200, { items: [], total: 0, page: 1, page_size: 20 }),
    "GET /api/v1/public/research-areas": () => json(200, { items: [] }),
    "GET /api/v1/public/faculties": () =>
      json(200, { faculties: [], other_departments: [] }),
  });
}

describe("public footer and reading pages (RM-116)", () => {
  it("shows the institution's contacts, the links and this year's copyright", async () => {
    contacts();
    publicApi();
    renderAt("/", { institution: ICT });

    const footer = await screen.findByRole("contentinfo");
    const contact = within(footer).getByRole("region", { name: "Contact" });
    expect(contact).toHaveTextContent(
      "1 Avenue Dispensaire Messassi, ZoatoupsiYaoundé, CameroonP.O. Box 526",
    );
    expect(
      within(contact).getByRole("link", { name: "+237 678 76 40 37" }),
    ).toHaveAttribute("href", "tel:+237678764037");
    expect(
      within(contact).getByRole("link", { name: "admin@ictuniversity.edu.cm" }),
    ).toHaveAttribute("href", "mailto:admin@ictuniversity.edu.cm");

    const links = within(footer).getByRole("navigation", {
      name: "ResearchMAP",
    });
    expect(
      within(links)
        .getAllByRole("link")
        .map((link) => [link.textContent, link.getAttribute("href")]),
    ).toEqual([
      ["Docs", "/docs"],
      ["Privacy", "/privacy"],
      ["Terms", "/terms"],
    ]);
    expect(footer).toHaveTextContent(
      `© ${new Date().getFullYear()} ResearchMAP`,
    );
    expect(footer).toHaveTextContent("Run by The ICT University");
  });

  it("leaves out contacts that aren't set", async () => {
    publicApi();
    renderAt("/");

    const footer = await screen.findByRole("contentinfo");
    expect(
      within(footer).queryByRole("region", { name: "Contact" }),
    ).toBeNull();
    expect(footer).not.toHaveTextContent("Run by");
    expect(
      within(footer).getByRole("link", { name: "Docs" }),
    ).toBeInTheDocument();
  });

  it("puts the same footer under the public search", async () => {
    contacts();
    publicApi();
    renderAt("/public/research", { institution: ICT });

    const footer = await screen.findByRole("contentinfo");
    expect(within(footer).getByRole("link", { name: "Terms" })).toHaveAttribute(
      "href",
      "/terms",
    );
  });

  it("opens the user guide with its section menu and this site's MCP address", async () => {
    contacts();
    publicApi();
    renderAt("/docs", { institution: ICT });

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Using ResearchMAP",
      }),
    ).toBeInTheDocument();
    const menu = screen.getByRole("navigation", {
      name: "User guide: on this page",
    });
    expect(
      within(menu)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual([
      // RM-118: the sections come from the API's guide; "Get help" stays local.
      "Search published research",
      "Sign in",
      "Supervise and examine",
      "Use an AI agent (MCP)",
      "Get help",
    ]);
    const supervisors = screen.getByRole("region", {
      name: "Supervise and examine",
    });
    expect(within(supervisors).getByText("Supervision").tagName).toBe("STRONG");
    expect(within(supervisors).getAllByRole("listitem")).toHaveLength(2);
    expect(within(menu).getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      "#sign-in",
    );
    expect(
      screen.getByText(
        `claude mcp add --transport http researchmap ${window.location.origin}/api/mcp`,
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/You are responsible for what your agent reads/),
    ).toBeInTheDocument();
  });

  it("names the university, its contact and the data protection law", async () => {
    contacts();
    publicApi();
    renderAt("/privacy", { institution: ICT });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Privacy notice" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Last updated 15 October 2026"),
    ).toBeInTheDocument();
    const who = screen.getByRole("region", { name: "Who runs ResearchMAP" });
    expect(who).toHaveTextContent(
      "ResearchMAP is run by The ICT University, 1 Avenue Dispensaire Messassi, Zoatoupsi, Yaoundé, Cameroon, P.O. Box 526.",
    );
    expect(
      within(who).getByRole("link", { name: "admin@ictuniversity.edu.cm" }),
    ).toHaveAttribute("href", "mailto:admin@ictuniversity.edu.cm");
    expect(
      screen.getByRole("region", { name: "Your rights" }),
    ).toHaveTextContent("Law No. 2024/017 of 23 December 2024");
  });

  it("states that Cameroonian law governs the terms", async () => {
    contacts();
    publicApi();
    renderAt("/terms", { institution: ICT });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Terms of use" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: "Law and contact" }),
    ).toHaveTextContent("These terms are governed by the laws of Cameroon.");
  });

  it("passes axe on the reading pages in both themes", async () => {
    contacts();
    publicApi();
    for (const path of ["/docs", "/privacy", "/terms"]) {
      renderAt(path, { institution: ICT });
      await screen.findByRole("heading", { level: 1 });
      expect(await seriousViolations()).toEqual([]);
      document.documentElement.dataset.theme = "dark";
      expect(await seriousViolations()).toEqual([]);
      delete document.documentElement.dataset.theme;
      cleanup();
    }
  });
});
