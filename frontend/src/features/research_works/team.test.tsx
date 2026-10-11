import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { header, json, me, mockApi, renderAt, role } from "../../test/api";
import {
  coResearcher,
  lead,
  researchWork,
  supervisor,
  teamOf,
  workflowAt,
} from "../../test/workflows";
import type { RoleAssignment } from "../identity/api";
import type { PortfolioItem, ViewCount } from "./api";

const coordinatorRole: RoleAssignment = role(
  "department_coordinator",
  "Department Coordinator",
  "a-coordinate",
);
const coordinator = () =>
  json(
    200,
    me({
      user: { id: "u5", email: "cora@researchmap.test", display_name: "Cora" },
      active_role: coordinatorRole,
      roles: [coordinatorRole],
      capabilities: ["workspace.department", "users.read_scoped"],
    }),
  );
const researcher = () => json(200, me());
const work = () =>
  json(200, researchWork({ audience: "department_coordinator" }));
const workflow = () => json(200, workflowAt("ACTIVE_RESEARCH"));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function people() {
  return screen.findByRole("region", { name: "People" });
}

describe("People panel", () => {
  it("shows the current team and earlier members, without reasons, to the owner", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": () => json(200, researchWork()),
      "GET /api/v1/research-works/w1/workflow": workflow,
      "GET /api/v1/research-works/w1/team": () =>
        json(
          200,
          teamOf({
            participants: [lead, coResearcher],
            assignments: [
              {
                ...supervisor,
                id: "as0",
                person: { id: "u9", display_name: "Ola Earlier" },
                ended_at: "2026-09-27T09:30:00Z",
                ended_by: { id: "u5", display_name: "Cora Coordinator" },
                eligible: null,
              },
              { ...supervisor, eligible: null },
            ],
          }),
        ),
    });
    renderAt("/research-works/w1");

    const panel = await people();
    const current = within(panel).getByRole("list", { name: "Current team" });
    expect(current).toHaveTextContent("Rui ResearcherLead researcher");
    expect(current).toHaveTextContent("Cleo ColleagueCo-researcher");
    expect(current).toHaveTextContent("Sam SupervisorSupervisor");
    expect(current).toHaveTextContent("Not assignedExaminer");
    const earlier = within(panel).getByRole("list", {
      name: "Earlier members",
    });
    expect(earlier).toHaveTextContent("Ola Earlier, Supervisor");
    expect(earlier).toHaveTextContent("ended by Cora Coordinator");
    expect(within(panel).queryByRole("button")).toBeNull();
  });

  it("lets the coordinator assign an eligible supervisor with a key and the team revision", async () => {
    const calls = mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/research-works/w1": work,
      "GET /api/v1/research-works/w1/workflow": workflow,
      "GET /api/v1/research-works/w1/team": [
        () => json(200, teamOf({ can_manage: true, team_revision: 3 })),
        () =>
          json(
            200,
            teamOf({
              can_manage: true,
              team_revision: 4,
              assignments: [supervisor],
            }),
          ),
      ],
      "GET /api/v1/research-works/w1/candidates": (_init, url) =>
        json(200, {
          items:
            url.searchParams.get("q") === "zz"
              ? []
              : [{ id: "u7", display_name: "Sam Supervisor" }],
          page: 1,
          page_size: 20,
          total: url.searchParams.get("q") === "zz" ? 0 : 1,
        }),
      "POST /api/v1/research-works/w1/assignments": () =>
        json(201, { team_revision: 4, assignment: supervisor, replaced: null }),
    });
    renderAt("/research-works/w1");

    const panel = await people();
    fireEvent.click(
      within(panel).getByRole("button", { name: "Assign supervisor" }),
    );
    const person = await within(panel).findByRole("combobox", {
      name: "Person",
    });
    await within(panel).findByRole("option", { name: "Sam Supervisor" });
    fireEvent.change(person, { target: { value: "u7" } });
    fireEvent.click(
      within(panel)
        .getAllByRole("button", { name: "Assign supervisor" })
        .at(-1)!,
    );

    await vi.waitFor(() =>
      expect(
        within(panel).getByRole("list", { name: "Current team" }),
      ).toHaveTextContent("Sam SupervisorSupervisor"),
    );
    const post = calls.find((call) => call.key.startsWith("POST"));
    expect(header(post?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(header(post?.init, "Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      role: "supervisor",
      user_id: "u7",
      replaces_id: null,
      reason: null,
      team_revision: 3,
    });
    const search = calls.find((call) => call.key.endsWith("/candidates"));
    expect(search).toBeDefined();
  });

  it("lets the coordinator make the supervisor the examiner too (RM-100)", async () => {
    const examiner = { ...supervisor, id: "as2", role: "examiner" as const };
    const calls = mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/research-works/w1": work,
      "GET /api/v1/research-works/w1/workflow": workflow,
      "GET /api/v1/research-works/w1/team": [
        () =>
          json(
            200,
            teamOf({
              can_manage: true,
              team_revision: 4,
              assignments: [supervisor],
            }),
          ),
        () =>
          json(
            200,
            teamOf({
              can_manage: true,
              team_revision: 5,
              assignments: [supervisor, examiner],
            }),
          ),
      ],
      "GET /api/v1/research-works/w1/candidates": () =>
        json(200, {
          items: [{ id: "u7", display_name: "Sam Supervisor" }],
          page: 1,
          page_size: 20,
          total: 1,
        }),
      "POST /api/v1/research-works/w1/assignments": () =>
        json(201, { team_revision: 5, assignment: examiner, replaced: null }),
    });
    renderAt("/research-works/w1");

    const panel = await people();
    fireEvent.click(
      within(panel).getByRole("button", { name: "Assign examiner" }),
    );
    expect(
      await within(panel).findByText(
        "Only people with the Supervisor role in this department are listed.",
      ),
    ).toBeInTheDocument();
    const person = within(panel).getByRole("combobox", { name: "Person" });
    await within(panel).findByRole("option", { name: "Sam Supervisor" });
    fireEvent.change(person, { target: { value: "u7" } });
    fireEvent.click(
      within(panel).getAllByRole("button", { name: "Assign examiner" }).at(-1)!,
    );

    await vi.waitFor(() =>
      expect(
        within(panel).getByRole("list", { name: "Current team" }),
      ).toHaveTextContent("Sam SupervisorExaminer"),
    );
    const post = calls.find((call) => call.key.startsWith("POST"));
    expect(JSON.parse(String(post?.init?.body))).toMatchObject({
      role: "examiner",
      user_id: "u7",
      team_revision: 4,
    });
  });

  it("requires a reason before replacing someone and sends nothing without one", async () => {
    const calls = mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/research-works/w1": work,
      "GET /api/v1/research-works/w1/workflow": workflow,
      "GET /api/v1/research-works/w1/team": () =>
        json(
          200,
          teamOf({
            can_manage: true,
            assignments: [{ ...supervisor, eligible: false }],
          }),
        ),
      "GET /api/v1/research-works/w1/candidates": () =>
        json(200, {
          items: [{ id: "u6", display_name: "Sue Supervisor" }],
          page: 1,
          page_size: 20,
          total: 1,
        }),
    });
    renderAt("/research-works/w1");

    const panel = await people();
    expect(panel).toHaveTextContent("No longer holds the Supervisor role");
    fireEvent.click(within(panel).getByRole("button", { name: "Replace" }));
    const person = await within(panel).findByRole("combobox", {
      name: "Person",
    });
    await within(panel).findByRole("option", { name: "Sue Supervisor" });
    fireEvent.change(person, { target: { value: "u6" } });
    fireEvent.click(
      within(panel).getByRole("button", { name: "Replace supervisor" }),
    );

    const summary = await screen.findByRole("alert");
    expect(summary).toHaveTextContent(
      "Give a reason of at least 10 characters.",
    );
    expect(calls.some((call) => call.key.startsWith("POST"))).toBe(false);
  });

  it("ends a co-researcher's participation with a reason", async () => {
    const calls = mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/research-works/w1": work,
      "GET /api/v1/research-works/w1/workflow": workflow,
      "GET /api/v1/research-works/w1/team": () =>
        json(
          200,
          teamOf({ can_manage: true, participants: [lead, coResearcher] }),
        ),
      "POST /api/v1/research-works/w1/participants/pt2/end": () =>
        json(200, { team_revision: 1, participant: coResearcher }),
    });
    renderAt("/research-works/w1");

    const panel = await people();
    fireEvent.click(within(panel).getByRole("button", { name: "End" }));
    fireEvent.change(await within(panel).findByRole("textbox"), {
      target: { value: "Moved to another project." },
    });
    fireEvent.click(
      within(panel).getByRole("button", {
        name: "End Cleo Colleague's participation",
      }),
    );

    await vi.waitFor(() =>
      expect(calls.some((call) => call.key.startsWith("POST"))).toBe(true),
    );
    const post = calls.find((call) => call.key.startsWith("POST"));
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      reason: "Moved to another project.",
      team_revision: 0,
    });
  });
});

const views: ViewCount[] = [
  {
    key: "department",
    label: "Department research works",
    count: 2,
    by_research_type: {
      BSC_PROJECT: 2,
      MASTERS_THESIS: 0,
      FACULTY_RESEARCH: 0,
    },
  },
  {
    key: "waiting",
    label: "Waiting for you",
    count: 1,
    by_research_type: {
      BSC_PROJECT: 1,
      MASTERS_THESIS: 0,
      FACULTY_RESEARCH: 0,
    },
  },
  {
    key: "unassigned",
    label: "Missing a supervisor or examiner",
    count: 0,
    by_research_type: {
      BSC_PROJECT: 0,
      MASTERS_THESIS: 0,
      FACULTY_RESEARCH: 0,
    },
  },
];

function item(overrides: Partial<PortfolioItem> = {}): PortfolioItem {
  return {
    id: "w1",
    title: "Low-cost sensor networks for campus energy demand",
    research_type: "BSC_PROJECT",
    status: "active",
    owner: { id: "u1", display_name: "Rui Researcher" },
    current_stage: { code: "SUPERVISOR_REVIEW", name: "Supervisor review" },
    waiting_for: { responsible: "supervisor", awaiting_assignment: false },
    supervisor: { id: "u7", display_name: "Sam Supervisor", eligible: true },
    examiner: null,
    updated_at: "2026-09-27T10:00:00Z",
    semester: null,
    ...overrides,
  };
}

describe("Research portfolio", () => {
  it("shows the role's views with counts and the list behind the chosen one", async () => {
    const calls = mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/research-works/summary": () => json(200, { views }),
      "GET /api/v1/research-works": (_init, url) =>
        json(200, {
          view: url.searchParams.get("view"),
          items:
            url.searchParams.get("view") === "waiting"
              ? [
                  item({
                    id: "w2",
                    title: "Edge models for air quality",
                    current_stage: {
                      code: "PROGRESS_REVIEW",
                      name: "Progress review",
                    },
                    waiting_for: {
                      responsible: "department_coordinator",
                      awaiting_assignment: false,
                    },
                    supervisor: null,
                  }),
                ]
              : [
                  item(),
                  item({
                    id: "w3",
                    title: "Accessible bus timetables",
                    waiting_for: {
                      responsible: "supervisor",
                      awaiting_assignment: true,
                    },
                    supervisor: {
                      id: "u7",
                      display_name: "Sam Supervisor",
                      eligible: false,
                    },
                  }),
                ],
          page: 1,
          page_size: 100,
          total: url.searchParams.get("view") === "waiting" ? 1 : 2,
        }),
    });
    renderAt("/research?view=department");

    const list = await screen.findByRole("list", {
      name: "Department research works",
    });
    const rows = within(list).getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("Waiting on: Sam Supervisor");
    expect(rows[1]).toHaveTextContent("Awaiting a supervisor");
    expect(rows[1]).toHaveTextContent("(no longer eligible)");
    expect(screen.getByText("2 research works")).toBeVisible();

    fireEvent.click(screen.getByRole("radio", { name: /Waiting for you/ }));
    const waiting = await screen.findByRole("list", {
      name: "Waiting for you",
    });
    expect(within(waiting).getAllByRole("listitem")).toHaveLength(1);
    expect(waiting).toHaveTextContent("Department Coordinator");
    expect(
      calls.filter((call) => call.key === "GET /api/v1/research-works"),
    ).toHaveLength(2);
  });

  it("says a view is empty the same way whether nothing exists or nothing is visible", async () => {
    mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/research-works/summary": () => json(200, { views }),
      "GET /api/v1/research-works": () =>
        json(200, {
          view: "unassigned",
          items: [],
          page: 1,
          page_size: 100,
          total: 0,
        }),
    });
    renderAt("/research?view=unassigned");

    expect(
      await screen.findByText(
        "Every research work has the supervisor or examiner it needs.",
      ),
    ).toBeVisible();
  });

  it("links each dashboard count to the list behind it", async () => {
    mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/system/readiness": () =>
        json(200, { status: "ready", dependencies: [] }),
      "GET /api/v1/research-works/summary": () => json(200, { views }),
    });
    renderAt("/workspace");

    const counts = await screen.findByRole("list", {
      name: "Research work counts",
    });
    expect(
      within(counts).getByRole("link", { name: "1 waiting for you" }),
    ).toHaveAttribute("href", "/research?view=waiting");
    expect(
      within(counts).getByRole("link", { name: "2 in your department" }),
    ).toHaveAttribute("href", "/research?view=department");
  });
});
