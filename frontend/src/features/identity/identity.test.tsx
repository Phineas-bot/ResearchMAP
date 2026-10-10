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
    renderAt("/workspace");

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
    renderAt("/workspace");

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
  sign_in_method: "password",
  locked_until: null,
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

  it("offers no Reviewer / Examiner role: supervisors also examine (RM-100)", async () => {
    mockApi({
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
    const options = within(within(form).getByLabelText("Role"))
      .getAllByRole("option")
      .map((option) => option.textContent);
    expect(options).toContain("Supervisor");
    expect(options).not.toContain("Reviewer / Examiner");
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

const universityOptions = () =>
  json(200, {
    email_code_enabled: true,
    email_code_domains: ["ictuniversity.edu.cm"],
  });
const enrollmentRequired = () =>
  json(409, {
    error: {
      code: "enrollment_required",
      message: "Choose your department to finish creating your account.",
      details: {
        departments: [
          {
            id: "d-cs",
            name: "Computer Science",
            faculty_name: "Faculty of Science",
          },
          {
            id: "d-math",
            name: "Mathematics",
            faculty_name: "Faculty of Science",
          },
        ],
      },
      request_id: "req-1",
    },
  });

function fillCode(email: string, code: string) {
  fireEvent.change(screen.getByLabelText("University email"), {
    target: { value: email },
  });
  fireEvent.change(screen.getByLabelText("Personal code"), {
    target: { value: code },
  });
}

describe("university-email sign-in (RM-094)", () => {
  it("is the default method and signs a returning person in with their code", async () => {
    const calls = mockApi({
      "GET /api/v1/me": signedOut,
      "GET /api/v1/auth/sign-in-options": universityOptions,
      "POST /api/v1/auth/email-code/sign-in": () => json(200, me()),
      "GET /api/v1/proposals": () =>
        json(200, { items: [], page: 1, page_size: 100, total: 0 }),
      "GET /api/v1/system/readiness": readiness,
    });
    renderAt("/sign-in");

    expect(
      await screen.findByRole("radio", { name: "University email" }),
    ).toHaveAttribute("aria-checked", "true");
    expect(
      screen.getByLabelText("University email"),
    ).toHaveAccessibleDescription(
      "Your address ending in @ictuniversity.edu.cm.",
    );
    fillCode("jane.doe@ictuniversity.edu.cm", "k7qm-4xpa-9trc");
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(
      await screen.findByRole("navigation", { name: "Workspace" }),
    ).toBeInTheDocument();
    const signIn = calls.find(
      (call) => call.key === "POST /api/v1/auth/email-code/sign-in",
    );
    expect(JSON.parse(String(signIn?.init?.body))).toEqual({
      email: "jane.doe@ictuniversity.edu.cm",
      code: "k7qm-4xpa-9trc",
    });
  });

  it("refuses other domains before calling the API, and emails a code on request", async () => {
    const calls = mockApi({
      "GET /api/v1/me": signedOut,
      "GET /api/v1/auth/sign-in-options": universityOptions,
      "POST /api/v1/auth/email-code": () => json(202, { status: "accepted" }),
    });
    renderAt("/sign-in");

    fireEvent.change(await screen.findByLabelText("University email"), {
      target: { value: "jane@gmail.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    expect(
      await screen.findAllByText(
        "Use your address ending in @ictuniversity.edu.cm.",
      ),
    ).not.toHaveLength(0);
    expect(
      calls.some((call) => call.key === "POST /api/v1/auth/email-code"),
    ).toBe(false);

    fireEvent.change(screen.getByLabelText("University email"), {
      target: { value: "jane.doe@ictuniversity.edu.cm" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Email me a code" }));

    expect(await screen.findByText("Check your email")).toBeInTheDocument();
    const request = calls.find(
      (call) => call.key === "POST /api/v1/auth/email-code",
    );
    expect(JSON.parse(String(request?.init?.body))).toEqual({
      email: "jane.doe@ictuniversity.edu.cm",
    });
  });

  it("asks a first-time person for their department, then creates the account", async () => {
    const calls = mockApi({
      "GET /api/v1/me": signedOut,
      "GET /api/v1/auth/sign-in-options": universityOptions,
      "POST /api/v1/auth/email-code/sign-in": [
        enrollmentRequired,
        () => json(200, me()),
      ],
      "GET /api/v1/proposals": () =>
        json(200, { items: [], page: 1, page_size: 100, total: 0 }),
      "GET /api/v1/system/readiness": readiness,
    });
    renderAt("/sign-in");

    await screen.findByLabelText("Personal code");
    fillCode("jane.doe@ictuniversity.edu.cm", "K7QM-4XPA-9TRC");
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    await screen.findByRole("heading", { name: "Welcome to ResearchMAP" });
    fireEvent.click(screen.getByRole("button", { name: "Create my account" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Fix 2 problems before creating your account",
    );
    fireEvent.change(screen.getByLabelText("Department"), {
      target: { value: "d-math" },
    });
    fireEvent.change(screen.getByLabelText("I am a"), {
      target: { value: "masters_student" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create my account" }));

    expect(
      await screen.findByRole("navigation", { name: "Workspace" }),
    ).toBeInTheDocument();
    const attempts = calls.filter(
      (call) => call.key === "POST /api/v1/auth/email-code/sign-in",
    );
    expect(JSON.parse(String(attempts[1]?.init?.body))).toEqual({
      email: "jane.doe@ictuniversity.edu.cm",
      code: "K7QM-4XPA-9TRC",
      department_id: "d-math",
      researcher_type: "masters_student",
    });
  });

  it("keeps password sign-in available", async () => {
    mockApi({
      "GET /api/v1/me": signedOut,
      "GET /api/v1/auth/sign-in-options": universityOptions,
    });
    renderAt("/sign-in");

    fireEvent.click(await screen.findByRole("radio", { name: "Password" }));

    expect(await screen.findByLabelText("Password")).toBeInTheDocument();
    expect(
      screen.getByText(/Your ResearchMAP administrator can reset it/),
    ).toBeInTheDocument();
  });
});

const jane: AdminUser = {
  ...amina,
  id: "u3",
  email: "jane.doe@ictuniversity.edu.cm",
  display_name: "Jane Doe",
  password_change_required: false,
  sign_in_method: "email_code",
  locked_until: "2026-10-05T10:15:00Z",
};

describe("account administration (RM-094)", () => {
  it("shows sign-in method and lock, and unlocks with the CSRF token", async () => {
    const calls = mockApi({
      "GET /api/v1/me": administrator,
      "GET /api/v1/admin/users": [
        () => users([jane, amina]),
        () => users([{ ...jane, locked_until: null }, amina]),
      ],
      "POST /api/v1/admin/users/u3/unlock": () =>
        json(200, { ...jane, locked_until: null }),
    });
    renderAt("/admin/users");

    const row = (
      await screen.findByText("Jane Doe", { selector: ".user-row__name" })
    ).closest("li") as HTMLElement;
    expect(row).toHaveTextContent("Locked");
    expect(row).toHaveTextContent("University email");
    expect(within(row).queryByText("Reset password")).toBeNull();
    fireEvent.click(
      within(row).getByRole("button", { name: "Unlock Jane Doe" }),
    );

    await waitFor(() =>
      expect(
        calls.some((call) => call.key === "POST /api/v1/admin/users/u3/unlock"),
      ).toBe(true),
    );
    const unlock = calls.find(
      (call) => call.key === "POST /api/v1/admin/users/u3/unlock",
    );
    expect(header(unlock?.init, "X-CSRF-Token")).toBe("csrf-123");
  });

  it("resets the password of a password account", async () => {
    const calls = mockApi({
      "GET /api/v1/me": administrator,
      "GET /api/v1/admin/users": () => users([amina]),
      "POST /api/v1/admin/users/u2/password": () => json(204),
    });
    renderAt("/admin/users");

    fireEvent.click(
      await screen.findByText("Reset password", {
        selector: ".grant__summary",
      }),
    );
    const form = screen.getByRole("form", {
      name: "Reset the password of Amina Okafor",
    });
    fireEvent.change(within(form).getByLabelText("New temporary password"), {
      target: { value: "temporary-password-2" },
    });
    fireEvent.click(
      within(form).getByRole("button", {
        name: "Reset password of Amina Okafor",
      }),
    );

    expect(
      await within(form).findByText("Password reset."),
    ).toBeInTheDocument();
    const reset = calls.find(
      (call) => call.key === "POST /api/v1/admin/users/u2/password",
    );
    expect(JSON.parse(String(reset?.init?.body))).toEqual({
      temporary_password: "temporary-password-2",
    });
  });

  it("edits a researcher profile", async () => {
    const calls = mockApi({
      "GET /api/v1/me": administrator,
      "GET /api/v1/admin/users": () => users([amina]),
      "GET /api/v1/departments": () =>
        json(200, {
          items: [
            {
              id: "d-cs",
              code: "CS",
              name: "Computer Science",
              status: "active",
              faculty_id: "f1",
            },
          ],
          page: 1,
          page_size: 100,
          total: 1,
        }),
      "PUT /api/v1/admin/users/u2/researcher-profile": () => json(200, amina),
    });
    renderAt("/admin/users");

    fireEvent.click(
      await screen.findByText("Researcher profile", {
        selector: ".grant__summary",
      }),
    );
    const form = screen.getByRole("form", {
      name: "Researcher profile of Amina Okafor",
    });
    await within(form).findByRole("option", { name: "Computer Science" });
    fireEvent.change(within(form).getByLabelText("Department"), {
      target: { value: "d-cs" },
    });
    fireEvent.change(within(form).getByLabelText("ORCID iD"), {
      target: { value: "0000-0002-1825-0097" },
    });
    fireEvent.click(
      within(form).getByRole("button", {
        name: "Save profile of Amina Okafor",
      }),
    );

    expect(await within(form).findByText("Profile saved.")).toBeInTheDocument();
    const saved = calls.find(
      (call) => call.key === "PUT /api/v1/admin/users/u2/researcher-profile",
    );
    expect(JSON.parse(String(saved?.init?.body))).toEqual({
      department_id: "d-cs",
      researcher_type: "bsc_student",
      institutional_identifier: null,
      orcid: "0000-0002-1825-0097",
      profile_visibility: "internal",
    });
  });
});

describe("sign-in options failure (RM-094 review)", () => {
  it("says university sign-in is unavailable and retries instead of hiding it", async () => {
    mockApi({
      "GET /api/v1/me": signedOut,
      "GET /api/v1/auth/sign-in-options": [
        () => problem(503, "service_unavailable", "Service unavailable."),
        universityOptions,
      ],
    });
    renderAt("/sign-in");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "University-email sign-in isn't available right now",
    );
    // Password accounts are not locked out while the check is failing.
    expect(screen.getByLabelText("Password")).toBeInTheDocument();

    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));

    expect(
      await screen.findByRole("radio", { name: "University email" }),
    ).toHaveAttribute("aria-checked", "true");
    expect(screen.getByLabelText("Personal code")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
