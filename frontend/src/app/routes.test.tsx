import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Me, RoleAssignment } from "../features/identity/api";
import { AppRoutes } from "./routes";

type Handler = (init: RequestInit | undefined) => Response;

function json(status: number, body?: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function problem(status: number, code: string, message: string): Response {
  return json(status, {
    error: { code, message, details: {}, request_id: "req-1" },
  });
}

const signedOut = () =>
  problem(401, "authentication_required", "Sign in to continue.");

function role(code: string, name: string, id: string): RoleAssignment {
  return {
    assignment_id: id,
    role_code: code,
    role_name: name,
    scope: {
      level: "department",
      faculty: null,
      department: { id: "cs", code: "CS", name: "Computer Science" },
    },
    starts_at: "2026-09-01T00:00:00Z",
    ends_at: null,
  };
}

const researcherRole = role("researcher", "Researcher", "a-research");
const supervisorRole = role("supervisor", "Supervisor", "a-supervise");

function me(overrides: Partial<Me> = {}): Me {
  return {
    user: { id: "u1", email: "rui@researchmap.test", display_name: "Rui" },
    password_change_required: false,
    active_role: researcherRole,
    roles: [researcherRole, supervisorRole],
    capabilities: ["workspace.research"],
    researcher_profile: null,
    csrf_token: "csrf-123",
    ...overrides,
  };
}

const readiness = () => json(200, { status: "ready", dependencies: [] });

/** Route fetch calls by "METHOD path"; each key may hold a queue of handlers. */
function mockApi(routes: Record<string, Handler | Handler[]>) {
  const calls: { key: string; init: RequestInit | undefined }[] = [];
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const key = `${init?.method ?? "GET"} ${url.pathname}`;
      calls.push({ key, init });
      const route = routes[key];
      const handler = Array.isArray(route)
        ? route.length > 1
          ? route.shift()
          : route[0]
        : route;
      if (!handler) throw new Error(`Unexpected request: ${key}`);
      return handler(init);
    },
  );
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

function header(init: RequestInit | undefined, name: string) {
  return (init?.headers as Record<string, string> | undefined)?.[name];
}

function renderAt(path: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("identity-aware workspace", () => {
  it("sends signed-out visitors to sign-in", async () => {
    mockApi({ "GET /api/v1/me": signedOut });

    renderAt("/admin/users");

    expect(
      await screen.findByRole("heading", { name: "Sign in" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it("shows the server's sign-in failure without revealing more", async () => {
    mockApi({
      "GET /api/v1/me": signedOut,
      "POST /api/v1/auth/sign-in": () =>
        problem(
          401,
          "invalid_credentials",
          "The email or password is incorrect.",
        ),
    });
    renderAt("/sign-in");

    fireEvent.change(await screen.findByLabelText("Email"), {
      target: { value: "rui@researchmap.test" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "wrong-password" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The email or password is incorrect.",
    );
  });

  it("signs in and shows navigation for the active role only", async () => {
    mockApi({
      "GET /api/v1/me": signedOut,
      "POST /api/v1/auth/sign-in": () => json(200, me()),
      "GET /api/v1/system/readiness": readiness,
    });
    renderAt("/sign-in");

    fireEvent.change(await screen.findByLabelText("Email"), {
      target: { value: "rui@researchmap.test" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "a-good-password" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    const nav = await screen.findByRole("navigation", { name: "Workspace" });
    expect(
      within(nav).getByRole("link", { name: "My research" }),
    ).toBeInTheDocument();
    expect(
      within(nav).queryByRole("link", { name: "Supervision" }),
    ).not.toBeInTheDocument();
    expect(
      within(nav).queryByRole("link", { name: "User administration" }),
    ).not.toBeInTheDocument();
  });

  it("switches roles through the server with the CSRF token", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/system/readiness": readiness,
      "PUT /api/v1/me/active-role": () =>
        json(
          200,
          me({
            active_role: supervisorRole,
            capabilities: ["workspace.supervision"],
          }),
        ),
    });
    renderAt("/");

    fireEvent.change(await screen.findByLabelText("Active role"), {
      target: { value: "a-supervise" },
    });

    const nav = screen.getByRole("navigation", { name: "Workspace" });
    expect(
      await within(nav).findByRole("link", { name: "Supervision" }),
    ).toBeInTheDocument();
    expect(
      within(nav).queryByRole("link", { name: "My research" }),
    ).not.toBeInTheDocument();
    const switchCall = calls.find(
      (call) => call.key === "PUT /api/v1/me/active-role",
    );
    expect(header(switchCall?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(JSON.parse(String(switchCall?.init?.body))).toEqual({
      assignment_id: "a-supervise",
    });
  });

  it("requires a temporary password to be changed first", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me({ password_change_required: true })),
    });

    renderAt("/");

    expect(
      await screen.findByRole("heading", { name: "Choose a new password" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it("signs out with the CSRF token and returns to sign-in", async () => {
    const calls = mockApi({
      "GET /api/v1/me": [() => json(200, me()), signedOut],
      "GET /api/v1/system/readiness": readiness,
      "POST /api/v1/auth/sign-out": () => json(204),
    });
    renderAt("/");

    fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));

    expect(
      await screen.findByRole("heading", { name: "Sign in" }),
    ).toBeInTheDocument();
    const signOutCall = calls.find(
      (call) => call.key === "POST /api/v1/auth/sign-out",
    );
    expect(header(signOutCall?.init, "X-CSRF-Token")).toBe("csrf-123");
  });

  it("relies on the backend, not hidden links, to refuse administration", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/admin/users": () =>
        problem(
          403,
          "forbidden",
          "Your active role does not allow this action.",
        ),
    });

    renderAt("/admin/users");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Your active role cannot administer users.",
    );
    expect(
      screen.queryByRole("button", { name: "Create user" }),
    ).not.toBeInTheDocument();
  });

  it("lets an administrator create a user with the CSRF token", async () => {
    const adminRole: RoleAssignment = {
      ...role("system_administrator", "System Administrator", "a-admin"),
      scope: { level: "institution", faculty: null, department: null },
    };
    const page = { items: [], page: 1, page_size: 100, total: 0 };
    const calls = mockApi({
      "GET /api/v1/me": () =>
        json(
          200,
          me({
            active_role: adminRole,
            roles: [adminRole],
            capabilities: ["identity.administration", "users.read_scoped"],
          }),
        ),
      "GET /api/v1/admin/users": () => json(200, page),
      "POST /api/v1/admin/users": () =>
        json(201, {
          id: "u2",
          email: "new@researchmap.test",
          display_name: "New Person",
          status: "active",
          password_change_required: true,
          roles: [],
          researcher_profile: null,
        }),
    });
    renderAt("/admin/users");

    const form = await screen.findByRole("form", { name: "Create user" });
    fireEvent.change(within(form).getByLabelText("Email"), {
      target: { value: "new@researchmap.test" },
    });
    fireEvent.change(within(form).getByLabelText("Display name"), {
      target: { value: "New Person" },
    });
    fireEvent.change(within(form).getByLabelText("Temporary password"), {
      target: { value: "temporary-password-1" },
    });
    fireEvent.click(within(form).getByRole("button", { name: "Create user" }));

    expect(await screen.findByText(/User created/)).toBeInTheDocument();
    const createCall = calls.find(
      (call) => call.key === "POST /api/v1/admin/users",
    );
    expect(header(createCall?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(
      screen.getByRole("link", { name: "User administration" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: "My research" }),
    ).not.toBeInTheDocument();
  });
});
