import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { createElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { type Institution, NO_INSTITUTION } from "../design/institution";
import { InstitutionProvider } from "../design/InstitutionProvider";
import type { Me, RoleAssignment } from "../features/identity/api";
import { GUIDE } from "./guide";
import { teamOf } from "./workflows";

/** Handlers may read the URL, for example to answer by query string. */
export type Handler = (
  init: RequestInit | undefined,
  url: URL,
) => Response | Promise<Response>;

export function json(status: number, body?: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export function problem(
  status: number,
  code: string,
  message: string,
): Response {
  return json(status, {
    error: { code, message, details: {}, request_id: "req-1" },
  });
}

export const signedOut = () =>
  problem(401, "authentication_required", "Sign in to continue.");

export function role(code: string, name: string, id: string): RoleAssignment {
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

export const researcherRole = role("researcher", "Researcher", "a-research");
export const supervisorRole = role("supervisor", "Supervisor", "a-supervise");

export function me(overrides: Partial<Me> = {}): Me {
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

export const readiness = () => json(200, { status: "ready", dependencies: [] });

/** Semesters of the 2026-27 academic year, newest first (RM-105). */
export const SEMESTERS = [
  {
    id: "s-spring",
    academic_period_id: "y2026",
    academic_period_code: "2026-27",
    term: "SPRING",
    name: "Spring 2027",
    starts_on: "2027-01-11",
    ends_on: "2027-05-15",
    status: "active",
    selectable: true,
    default: false,
  },
  {
    id: "s-fall",
    academic_period_id: "y2026",
    academic_period_code: "2026-27",
    term: "FALL",
    name: "Fall 2026",
    starts_on: "2026-09-01",
    ends_on: "2026-12-20",
    status: "active",
    selectable: true,
    default: true,
  },
] as const;

/** Route fetch calls by "METHOD path"; each key may hold a queue of handlers. */
export function mockApi(given: Record<string, Handler | Handler[]>) {
  // Shared screens ask for these; tests that don't care get the plain answers.
  const routes: Record<string, Handler | Handler[]> = {
    "GET /api/v1/notifications": () =>
      json(200, {
        items: [],
        page: 1,
        page_size: 50,
        total: 0,
        unread_count: 0,
      }),
    "GET /api/v1/research-works/summary": () => json(200, { views: [] }),
    "GET /api/v1/semesters": () => json(200, { items: SEMESTERS }),
    "GET /api/v1/research-works/w1/team": () => json(200, teamOf()),
    "GET /api/v1/research-works/w1/submissions": () =>
      json(200, {
        prepared: true,
        items: [],
        upload_policy: { max_bytes: 52428800, allowed_types: ["pdf", "docx"] },
      }),
    "GET /api/v1/research-works/w1/metadata": () =>
      json(200, {
        research_work_id: "w1",
        registered_title: "Occupancy-aware heating schedules",
        can_validate: false,
        submissions: [],
      }),
    "GET /api/v1/submission-versions/v1/compliance-reports": () =>
      json(200, { submission_version_id: "v1", items: [] }),
    // The user guide behind /docs (RM-118).
    "GET /api/v1/guide": () => json(200, GUIDE),
    // University-email sign-in is off unless a test switches it on (RM-094).
    "GET /api/v1/auth/sign-in-options": () =>
      json(200, { email_code_enabled: false, email_code_domains: [] }),
    // Agent access is off unless a test switches it on (RM-098).
    "GET /api/v1/agent-connections": () =>
      problem(404, "agent_access_disabled", "Agent access is turned off."),
    // Optional AI assistance is off unless a test switches it on (RM-081).
    "GET /api/v1/ai-assistance/status": () =>
      json(200, { state: "disabled", provider: null, model: null }),
    // Published literature is off unless a test switches it on (RM-115).
    "GET /api/v1/proposals/p1/literature": () =>
      json(200, { enabled: false, reference_version_number: 2, search: null }),
    "GET /api/v1/research-works/w1/outputs": () =>
      json(200, { items: [], allowed_types: [], can_create: false }),
    // Nothing classified, and nothing the viewer may do, unless a test says so (RM-096).
    "GET /api/v1/research-works/w1/classifications": () =>
      json(200, {
        research_work_id: "w1",
        research_areas: [],
        technologies: [],
        can_propose: false,
        can_decide: false,
        options: { research_areas: [], technologies: [] },
      }),
    ...given,
  };
  const calls: { key: string; init: RequestInit | undefined; url: URL }[] = [];
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const key = `${init?.method ?? "GET"} ${url.pathname}`;
      calls.push({ key, init, url });
      const route = routes[key];
      const handler = Array.isArray(route)
        ? route.length > 1
          ? route.shift()
          : route[0]
        : route;
      if (!handler) throw new Error(`Unexpected request: ${key}`);
      return handler(init, url);
    },
  );
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

export function header(init: RequestInit | undefined, name: string) {
  return (init?.headers as Record<string, string> | undefined)?.[name];
}

export function renderAt(
  path: string,
  { institution = NO_INSTITUTION }: { institution?: Institution } = {},
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    createElement(InstitutionProvider, {
      value: institution,
      children: createElement(
        QueryClientProvider,
        { client: queryClient },
        createElement(
          MemoryRouter,
          { initialEntries: [path] },
          createElement(AppRoutes),
        ),
      ),
    }),
  );
}
