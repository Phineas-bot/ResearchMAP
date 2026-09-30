import {
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  header,
  json,
  me,
  mockApi,
  problem,
  readiness,
  renderAt,
  role,
  signedOut,
} from "../../test/api";
import type { AdminUser, RoleAssignment } from "./api";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("sign-in form", () => {
  it("lists missing fields in a focused summary without calling the API", async () => {
    const calls = mockApi({ "GET /api/v1/me": signedOut });
    renderAt("/sign-in");

    fireEvent.click(await screen.findByRole("button", { name: "Sign in" }));

    const summary = await screen.findByRole("alert");
    expect(summary).toHaveTextContent("Fix 2 problems before signing in");
    await waitFor(() => expect(summary).toHaveFocus());
    expect(screen.getByLabelText("Email")).toHaveAccessibleDescription(
      "Enter your email address.",
    );
    expect(screen.getByLabelText("Password")).toHaveAccessibleDescription(
      "Enter your password.",
    );
    expect(calls.some((call) => call.key === "POST /api/v1/auth/sign-in")).toBe(
      false,
    );
  });

  it("says what ResearchMAP records and how long a session lasts", async () => {
    mockApi({ "GET /api/v1/me": signedOut });
    renderAt("/sign-in");

    expect(
      await screen.findByText("Every saved revision of a proposal"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/signed out after 30 minutes without activity/),
    ).toBeInTheDocument();
  });
});

describe("forced password change", () => {
  it("checks the new password before sending it", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me({ password_change_required: true })),
    });
    renderAt("/");

    fireEvent.change(await screen.findByLabelText("Temporary password"), {
      target: { value: "temporary-password-1" },
    });
    fireEvent.change(screen.getByLabelText("New password"), {
      target: { value: "short" },
    });
    fireEvent.change(screen.getByLabelText("Confirm new password"), {
      target: { value: "different" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save password" }));

    expect(
      await screen.findByText("Use at least 12 characters."),
    ).toBeInTheDocument();
    expect(screen.getByText("The passwords do not match.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("alert")).toHaveFocus());
    expect(
      calls.some((call) => call.key === "POST /api/v1/auth/password"),
    ).toBe(false);
  });

  it("changes the password with the CSRF token and opens the workspace", async () => {
    const calls = mockApi({
      "GET /api/v1/me": [
        () => json(200, me({ password_change_required: true })),
        () => json(200, me()),
      ],
      "POST /api/v1/auth/password": () => json(204),
      "GET /api/v1/proposals": () =>
        json(200, { items: [], page: 1, page_size: 100, total: 0 }),
      "GET /api/v1/system/readiness": readiness,
    });
    renderAt("/");

    fireEvent.change(await screen.findByLabelText("Temporary password"), {
      target: { value: "temporary-password-1" },
    });
    fireEvent.change(screen.getByLabelText("New password"), {
      target: { value: "a-much-better-password" },
    });
    fireEvent.change(screen.getByLabelText("Confirm new password"), {
      target: { value: "a-much-better-password" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save password" }));

    expect(
      await screen.findByRole("navigation", { name: "Workspace" }),
    ).toBeInTheDocument();
    const change = calls.find(
      (call) => call.key === "POST /api/v1/auth/password",
    );
    expect(header(change?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(JSON.parse(String(change?.init?.body))).toEqual({
      current_password: "temporary-password-1",
      new_password: "a-much-better-password",
    });
  });
});

const adminRole: RoleAssignment = {
  ...role("system_administrator", "System Administrator", "a-admin"),
  scope: { level: "institution", faculty: null, department: null },
};
const administrator = () =>
  json(
    200,
    me({
      active_role: adminRole,
      roles: [adminRole],
      capabilities: ["identity.administration", "users.read_scoped"],
    }),
  );
const amina: AdminUser = {
  id: "u2",
  email: "amina@researchmap.test",
  display_name: "Amina Okafor",
  status: "active",
  password_change_required: true,
  roles: [role("researcher", "Researcher", "a-research")],
  researcher_profile: null,
};
const users = (items: AdminUser[]) =>
  json(200, { items, page: 1, page_size: 100, total: items.length });

describe("user administration", () => {
  it("shows a loading skeleton", async () => {
    mockApi({
      "GET /api/v1/me": administrator,
      "GET /api/v1/admin/users": () => new Promise<Response>(() => undefined),
    });
    renderAt("/admin/users");

    expect(await screen.findByText("Loading users…")).toBeInTheDocument();
  });

  it("shows a failure with its reference and a retry", async () => {
    mockApi({
      "GET /api/v1/me": administrator,
      "GET /api/v1/admin/users": [
        () => problem(503, "service_unavailable", "Service unavailable."),
        () => users([amina]),
      ],
    });
    renderAt("/admin/users");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Users couldn't be loaded");
    expect(alert).toHaveTextContent("Reference: req-1");
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByRole("list", { name: "Users" }),
    ).toBeInTheDocument();
  });

  it("explains an empty directory", async () => {
    mockApi({
      "GET /api/v1/me": administrator,
      "GET /api/v1/admin/users": () => users([]),
    });
    renderAt("/admin/users");

    expect(
      await screen.findByRole("heading", { name: "No users yet" }),
    ).toBeInTheDocument();
  });

  it("lists people with their status and roles", async () => {
    mockApi({
      "GET /api/v1/me": administrator,
      "GET /api/v1/admin/users": () => users([amina]),
    });
    renderAt("/admin/users");

    const row = (
      await screen.findByText("Amina Okafor", { selector: ".user-row__name" })
    ).closest("li") as HTMLElement;
    expect(row).toHaveTextContent("Amina Okafor");
    expect(row).toHaveTextContent("Active");
    expect(row).toHaveTextContent("Temporary password");
    expect(
      within(row).getByRole("list", { name: "Roles of Amina Okafor" }),
    ).toHaveTextContent("Researcher · Computer Science");
    expect(
      within(row).getByRole("button", {
        name: "Revoke Researcher from Amina Okafor",
      }),
    ).toBeInTheDocument();
    expect(
      within(row).getByRole("button", { name: "Deactivate Amina Okafor" }),
    ).toBeInTheDocument();
  });

  it("validates a new account before creating it", async () => {
    const calls = mockApi({
      "GET /api/v1/me": administrator,
      "GET /api/v1/admin/users": () => users([amina]),
    });
    renderAt("/admin/users");

    const form = await screen.findByRole("form", { name: "Create user" });
    fireEvent.change(within(form).getByLabelText("Email"), {
      target: { value: "not-an-email" },
    });
    fireEvent.click(within(form).getByRole("button", { name: "Create user" }));

    const summary = await within(form).findByRole("alert");
    expect(summary).toHaveTextContent(
      "Fix 3 problems before creating the user",
    );
    await waitFor(() => expect(summary).toHaveFocus());
    expect(within(form).getByLabelText("Email")).toHaveAccessibleDescription(
      "Enter an email address like name@example.edu.",
    );
    expect(calls.some((call) => call.key === "POST /api/v1/admin/users")).toBe(
      false,
    );
  });

  it("asks for a department before granting a department role", async () => {
    const calls = mockApi({
      "GET /api/v1/me": administrator,
      "GET /api/v1/admin/users": () => users([amina]),
      "GET /api/v1/departments": () =>
        json(200, { items: [], page: 1, page_size: 100, total: 0 }),
    });
    renderAt("/admin/users");

    fireEvent.click(await screen.findByText("Grant a role"));
    const form = screen.getByRole("form", {
      name: "Grant role to Amina Okafor",
    });
    fireEvent.click(
      within(form).getByRole("button", { name: "Grant role to Amina Okafor" }),
    );

    expect(await within(form).findByRole("alert")).toHaveTextContent(
      "Department: Choose a department.",
    );
    expect(
      calls.some((call) => call.key.startsWith("POST /api/v1/admin/users/u2")),
    ).toBe(false);
  });
});
