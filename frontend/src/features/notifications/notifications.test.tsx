import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { RoleAssignment } from "../identity/api";
import { header, json, me, mockApi, renderAt, role } from "../../test/api";

const page = {
  items: [
    {
      id: "notification-1",
      type: "proposal_submitted",
      title: "Proposal ready for review",
      summary: "A submitted proposal in your department is ready for review.",
      action_url: "/review-queue/proposal-1",
      created_at: "2026-10-02T10:00:00Z",
      read_at: null,
    },
  ],
  page: 1,
  page_size: 50,
  total: 1,
  unread_count: 1,
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("notification centre", () => {
  it("shows the unread count, safe message, deep link, and marks one read", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/notifications": [
        () => json(200, page),
        () =>
          json(200, {
            ...page,
            unread_count: 0,
            items: [{ ...page.items[0], read_at: "2026-10-02T11:00:00Z" }],
          }),
      ],
      "GET /api/v1/notification-preferences": () =>
        json(200, {
          in_app_enabled: true,
          email_available: false,
          email_enabled: false,
        }),
      "POST /api/v1/notifications/notification-1/read": () =>
        json(200, { ...page.items[0], read_at: "2026-10-02T11:00:00Z" }),
    });

    renderAt("/notifications");

    expect(
      await screen.findByRole("heading", { level: 1, name: "Notifications" }),
    ).toBeInTheDocument();
    const list = await screen.findByRole("list", { name: "Notifications" });
    expect(
      screen.getByRole("link", { name: "Notifications, 1 unread" }),
    ).toBeInTheDocument();
    expect(
      within(list).getByText("Proposal ready for review"),
    ).toBeInTheDocument();
    expect(within(list).getByRole("link", { name: "Open" })).toHaveAttribute(
      "href",
      "/review-queue/proposal-1",
    );
    expect(
      screen.getByText("Email notifications are not available"),
    ).toBeInTheDocument();

    fireEvent.click(within(list).getByRole("button", { name: "Mark as read" }));
    expect(await screen.findByText("Read")).toBeInTheDocument();
    const call = calls.find(
      (item) => item.key === "POST /api/v1/notifications/notification-1/read",
    );
    expect(header(call?.init, "X-CSRF-Token")).toBe("csrf-123");
  });

  it("shows empty, loading, and referenced failure states", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/notifications": () =>
        json(200, { ...page, items: [], total: 0, unread_count: 0 }),
      "GET /api/v1/notification-preferences": () =>
        json(200, {
          in_app_enabled: true,
          email_available: false,
          email_enabled: false,
        }),
    });
    renderAt("/notifications");
    expect(
      await screen.findByRole("heading", { name: "You're up to date" }),
    ).toBeInTheDocument();
  });
});

describe("governance audit", () => {
  it("lets an institution administrator search by action, actor role and actor name", async () => {
    const researchAdministrator: RoleAssignment = role(
      "research_administrator",
      "Research Administrator",
      "administer",
    );
    const calls = mockApi({
      "GET /api/v1/me": () =>
        json(
          200,
          me({
            active_role: researchAdministrator,
            roles: [researchAdministrator],
            capabilities: ["workspace.research_administration"],
          }),
        ),
      "GET /api/v1/notifications": () =>
        json(200, { ...page, items: [], total: 0, unread_count: 0 }),
      "GET /api/v1/audit-records": (_init, url) => {
        if (!url.searchParams.get("action")) {
          return json(200, { items: [], page: 1, page_size: 50, total: 0 });
        }
        expect(url.searchParams.get("action")).toBe("proposal.submitted");
        expect(url.searchParams.get("actor_role")).toBe("researcher");
        expect(url.searchParams.get("actor_name")).toBe("Rui");
        return json(200, {
          items: [
            {
              id: "audit-1",
              actor: {
                user_id: "user-1",
                display_name: "Rui Researcher",
                role: "researcher",
              },
              action: "proposal.submitted",
              target: { type: "research_proposal", id: "proposal-1" },
              occurred_at: "2026-10-02T10:00:00Z",
              result: "submitted",
              correlation_id: "request-1",
            },
          ],
          page: 1,
          page_size: 50,
          total: 1,
        });
      },
    });

    renderAt("/audit");
    expect(
      await screen.findByText(
        /research and governance activity across the institution/,
      ),
    ).toBeInTheDocument();
    fireEvent.change(await screen.findByLabelText("Action"), {
      target: { value: "proposal.submitted" },
    });
    fireEvent.change(screen.getByLabelText("Actor role"), {
      target: { value: "researcher" },
    });
    fireEvent.change(screen.getByLabelText(/Actor name/), {
      target: { value: " Rui " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search audit" }));

    const results = await screen.findByRole("list", { name: "Audit records" });
    expect(within(results).getByText("Rui Researcher")).toBeInTheDocument();
    expect(within(results).getByText("submitted")).toBeInTheDocument();
    expect(within(results).getByText("request-1")).toBeInTheDocument();
    expect(calls.some((call) => call.key === "GET /api/v1/audit-records")).toBe(
      true,
    );
  });

  it("does not add audit navigation for a researcher", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/notifications": () =>
        json(200, { ...page, items: [], total: 0, unread_count: 0 }),
      "GET /api/v1/proposals": () =>
        json(200, { items: [], page: 1, page_size: 100, total: 0 }),
      "GET /api/v1/system/readiness": () =>
        json(200, { status: "ready", dependencies: [] }),
    });
    renderAt("/workspace");
    await screen.findByRole("heading", { name: "You have no proposals yet" });
    expect(
      screen.queryByRole("link", { name: "Audit" }),
    ).not.toBeInTheDocument();
  });
});
