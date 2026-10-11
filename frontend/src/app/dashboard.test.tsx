import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { RoleAssignment } from "../features/identity/api";
import type { ProposalSummary } from "../features/proposals/api";
import {
  json,
  me,
  mockApi,
  problem,
  readiness,
  renderAt,
  role,
} from "../test/api";

const older: ProposalSummary = {
  id: "p1",
  title: "Accessible bus timetables",
  research_type: "BSC_PROJECT",
  status: "draft",
  department: { id: "cs", code: "CS", name: "Computer Science" },
  owner: { id: "u1", display_name: "Rui Researcher" },
  submitted_at: null,
  submitted_version_number: null,
  decided_at: null,
  semester: null,
  current_version_number: 4,
  created_at: "2026-05-01T10:00:00Z",
  updated_at: "2026-05-12T10:00:00Z",
};

const latest: ProposalSummary = {
  ...older,
  id: "p2",
  title: "Low-cost sensor networks for campus energy demand",
  research_type: "MASTERS_THESIS",
  current_version_number: 3,
  updated_at: "2026-09-26T10:00:00Z",
};

const page = (items: ProposalSummary[]) =>
  json(200, { items, page: 1, page_size: 100, total: items.length });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("researcher dashboard", () => {
  it("greets the researcher and puts the latest proposal first", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/proposals": () => page([older, latest]),
      "GET /api/v1/system/readiness": readiness,
    });

    renderAt("/workspace");

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: /^Good (morning|afternoon|evening), Rui$/,
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Researcher · Computer Science", { selector: "p" }),
    ).toBeInTheDocument();

    const nextStep = (
      await screen.findByRole("heading", { name: "Your next step" })
    ).closest("section") as HTMLElement;
    expect(
      within(nextStep).getByRole("heading", { name: latest.title }),
    ).toBeInTheDocument();
    expect(nextStep).toHaveTextContent("Only you can see it.");
    expect(
      within(nextStep).getByRole("link", { name: "Continue editing" }),
    ).toHaveAttribute("href", "/proposals/p2/edit");

    const others = screen
      .getByRole("heading", { name: "Your other proposals" })
      .closest("section") as HTMLElement;
    expect(
      within(others).getByRole("link", { name: older.title }),
    ).toHaveAttribute("href", "/proposals/p1");
    expect(
      within(others).getByRole("link", { name: "All proposals" }),
    ).toHaveAttribute("href", "/proposals");
    // RM-110: dashboards no longer show the service status card.
    expect(
      screen.queryByRole("heading", { name: "Service status" }),
    ).toBeNull();
  });

  it("offers no editing once the latest proposal is submitted", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/proposals": () =>
        page([
          {
            ...latest,
            status: "submitted",
            submitted_at: "2026-09-26T11:00:00Z",
            submitted_version_number: 3,
          },
        ]),
      "GET /api/v1/system/readiness": readiness,
    });

    renderAt("/workspace");

    const nextStep = (
      await screen.findByRole("heading", { name: "Your next step" })
    ).closest("section") as HTMLElement;
    expect(nextStep).toHaveTextContent("submitted");
    expect(nextStep).toHaveTextContent(
      "You and your department coordinator can see it.",
    );
    expect(
      within(nextStep).queryByRole("link", { name: "Continue editing" }),
    ).not.toBeInTheDocument();
  });

  it("shows a loading skeleton for proposals", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/proposals": () => new Promise<Response>(() => undefined),
      "GET /api/v1/system/readiness": readiness,
    });

    renderAt("/workspace");

    expect(
      await screen.findByText("Loading your proposals…"),
    ).toBeInTheDocument();
  });

  it("invites a researcher without proposals to start one", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/proposals": () => page([]),
      "GET /api/v1/system/readiness": readiness,
    });

    renderAt("/workspace");

    expect(
      await screen.findByRole("heading", { name: "You have no proposals yet" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Start a proposal" }),
    ).toHaveAttribute("href", "/proposals/new");
  });

  it("shows a failure with its reference and a retry", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/proposals": [
        () => problem(500, "internal_error", "Something went wrong."),
        () => page([latest]),
      ],
      "GET /api/v1/system/readiness": readiness,
    });

    renderAt("/workspace");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Your proposals couldn't be loaded");
    expect(alert).toHaveTextContent("Reference: req-1");
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByRole("heading", { name: latest.title }),
    ).toBeInTheDocument();
  });
});

describe("dashboard for other roles", () => {
  it("links to the role's areas and never requests proposals", async () => {
    const coordinator: RoleAssignment = role(
      "department_coordinator",
      "Department Coordinator",
      "a-coordinate",
    );
    const calls = mockApi({
      "GET /api/v1/me": () =>
        json(
          200,
          me({
            active_role: coordinator,
            roles: [coordinator],
            capabilities: ["workspace.department", "users.read_scoped"],
          }),
        ),
      "GET /api/v1/system/readiness": readiness,
    });

    renderAt("/workspace");

    const areas = (
      await screen.findByRole("heading", { name: "Your workspace" })
    ).closest("section") as HTMLElement;
    expect(
      within(areas).getByRole("link", { name: "Review queue" }),
    ).toHaveAttribute("href", "/review-queue");
    expect(calls.some((call) => call.key === "GET /api/v1/proposals")).toBe(
      false,
    );
  });
});

describe("app shell", () => {
  it("offers a skip link to the main content", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/proposals": () => page([]),
      "GET /api/v1/system/readiness": readiness,
    });

    renderAt("/workspace");

    const skip = await screen.findByRole("link", {
      name: "Skip to main content",
    });
    expect(skip).toHaveAttribute("href", "#content");
    expect(screen.getByRole("main")).toHaveAttribute("id", "content");
    expect(screen.getByRole("banner")).toBeInTheDocument();
    expect(
      screen.getByRole("navigation", { name: "Workspace" }),
    ).toBeInTheDocument();
  });

  it("gives phones one menu with navigation and the role switcher", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/proposals": () => page([latest]),
      "GET /api/v1/system/readiness": readiness,
    });
    renderAt("/workspace");

    fireEvent.click(await screen.findByRole("button", { name: "Open menu" }));

    const menu = await screen.findByRole("dialog", { name: "Menu" });
    expect(
      within(menu).getByRole("combobox", { name: "Active role" }),
    ).toBeInTheDocument();
    fireEvent.click(within(menu).getByRole("link", { name: "Proposals" }));

    expect(
      await screen.findByRole("heading", { level: 1, name: "Proposals" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
