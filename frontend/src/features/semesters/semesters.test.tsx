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
  renderAt,
  role,
  SEMESTERS,
} from "../../test/api";
import type { RoleAssignment } from "../identity/api";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const coordinatorRole: RoleAssignment = role(
  "department_coordinator",
  "Department Coordinator",
  "a-coordinate",
);
const coordinator = () =>
  json(
    200,
    me({
      active_role: coordinatorRole,
      roles: [coordinatorRole],
      capabilities: ["workspace.department", "users.read_scoped"],
    }),
  );
const curatorRole: RoleAssignment = {
  ...role("research_administrator", "Research Administrator", "a-curator"),
  scope: { level: "institution", faculty: null, department: null },
};
const curator = () =>
  json(
    200,
    me({
      active_role: curatorRole,
      roles: [curatorRole],
      capabilities: ["workspace.research_administration"],
    }),
  );

const byType = (bsc: number, masters: number) => ({
  BSC_PROJECT: bsc,
  MASTERS_THESIS: masters,
  FACULTY_RESEARCH: 0,
});
const views = [
  {
    key: "department",
    label: "Department research works",
    count: 3,
    by_research_type: byType(2, 1),
  },
  {
    key: "waiting",
    label: "Waiting for you",
    count: 1,
    by_research_type: byType(1, 0),
  },
];
const fall = {
  id: "s-fall",
  name: "Fall 2026",
  academic_period_code: "2026-27",
};

function work(id: string, title: string, semester: typeof fall | null) {
  return {
    id,
    title,
    research_type: "BSC_PROJECT",
    status: "active",
    owner: { id: "u1", display_name: "Rui Researcher" },
    current_stage: { code: "SUPERVISOR_REVIEW", name: "Supervisor review" },
    waiting_for: { responsible: "supervisor", awaiting_assignment: false },
    supervisor: null,
    examiner: null,
    updated_at: "2026-09-27T10:00:00Z",
    semester,
  };
}

describe("semesters and research types (RM-105)", () => {
  it("filters the portfolio by research type and semester through the address", async () => {
    const calls = mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/research-works/summary": () => json(200, { views }),
      "GET /api/v1/research-works": (_init, url) => {
        const filtered = url.searchParams.get("semester") === "none";
        const items = filtered
          ? [work("w2", "Accessible bus timetables", null)]
          : [work("w1", "Campus energy demand", fall)];
        return json(200, {
          view: "department",
          items,
          page: 1,
          page_size: 100,
          total: items.length,
        });
      },
    });
    renderAt("/research?view=department&type=BSC_PROJECT");

    const list = await screen.findByRole("list", {
      name: "Department research works",
    });
    const [row] = within(list).getAllByRole("listitem");
    expect(within(row!).getByText("BSc project")).toHaveClass("chip");
    expect(within(row!).getByText("Fall 2026")).toHaveClass("chip");
    const types = screen.getByRole("radiogroup", { name: "Research type" });
    expect(within(types).getByRole("radio", { name: "BSc" })).toBeChecked();
    let listed = calls.filter(
      (call) => call.key === "GET /api/v1/research-works",
    );
    expect(listed.at(-1)?.url.searchParams.get("research_type")).toBe(
      "BSC_PROJECT",
    );
    // The view counts follow the filter.
    const summary = calls.filter(
      (call) => call.key === "GET /api/v1/research-works/summary",
    );
    expect(summary.at(-1)?.url.searchParams.get("research_type")).toBe(
      "BSC_PROJECT",
    );

    const semester = screen.getByLabelText("Semester");
    expect(
      within(semester)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual([
      "All semesters",
      "Spring 2027 · 2026-27",
      "Fall 2026 · 2026-27",
      "No semester",
    ]);
    fireEvent.change(semester, { target: { value: "none" } });

    expect(
      await screen.findByRole("link", { name: "Accessible bus timetables" }),
    ).toBeInTheDocument();
    listed = calls.filter((call) => call.key === "GET /api/v1/research-works");
    const last = listed.at(-1)?.url.searchParams;
    expect(last?.get("semester")).toBe("none");
    expect(last?.get("research_type")).toBe("BSC_PROJECT");
    expect(last?.get("view")).toBe("department");
    expect(screen.getByText("1 research work")).toBeVisible();
  });

  it("offers to clear filters that match nothing", async () => {
    mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/research-works/summary": () => json(200, { views }),
      "GET /api/v1/research-works": (_init, url) =>
        json(200, {
          view: "department",
          items: url.searchParams.has("research_type")
            ? []
            : [work("w1", "Campus energy demand", fall)],
          page: 1,
          page_size: 100,
          total: url.searchParams.has("research_type") ? 0 : 1,
        }),
    });
    renderAt("/research?type=FACULTY_RESEARCH");

    expect(
      await screen.findByText("No research works match these filters"),
    ).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", {
        name: "Show every research type and semester",
      }),
    );
    expect(
      await screen.findByRole("link", { name: "Campus energy demand" }),
    ).toBeInTheDocument();
  });

  it("shows staff the counts by research type for the current semester", async () => {
    const calls = mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/research-works/summary": () => json(200, { views }),
    });
    renderAt("/workspace");

    const section = await screen.findByRole("region", {
      name: "By research type",
    });
    expect(within(section).getByLabelText("Semester")).toHaveValue("s-fall");
    const bsc = within(section).getByRole("article", { name: "BSc projects" });
    const department = within(bsc).getByRole("link", { name: "2" });
    expect(department).toHaveAttribute(
      "href",
      "/research?view=department&type=BSC_PROJECT&semester=s-fall",
    );
    const masters = within(section).getByRole("article", {
      name: "Master's theses",
    });
    expect(
      within(masters)
        .getAllByRole("link")
        .map((l) => l.textContent),
    ).toEqual(["1", "0"]);
    await waitFor(() =>
      expect(
        calls.some(
          (call) =>
            call.key === "GET /api/v1/research-works/summary" &&
            call.url.searchParams.get("semester") === "s-fall",
        ),
      ).toBe(true),
    );
    expect(
      screen.queryByRole("heading", { name: "Service status" }),
    ).toBeNull();
  });

  it("lets research administrators add semesters inside an academic year", async () => {
    const calls = mockApi({
      "GET /api/v1/me": curator,
      "GET /api/v1/faculties": () =>
        json(200, { items: [], page: 1, page_size: 100, total: 0 }),
      "GET /api/v1/departments": () =>
        json(200, { items: [], page: 1, page_size: 100, total: 0 }),
      "GET /api/v1/academic-periods": () =>
        json(200, {
          items: [
            {
              id: "y2026",
              code: "2026-27",
              name: "Academic year 2026/27",
              starts_on: "2026-09-01",
              ends_on: "2027-08-31",
              status: "active",
            },
          ],
          page: 1,
          page_size: 100,
          total: 1,
        }),
      "GET /api/v1/semesters": () => json(200, { items: SEMESTERS }),
      "POST /api/v1/admin/semesters": () =>
        json(201, {
          ...SEMESTERS[0],
          id: "s-summer",
          term: "SUMMER",
          name: "Summer 2027",
        }),
    });
    renderAt("/research-administration");

    const list = await screen.findByRole("list", {
      name: "Semesters of 2026-27",
    });
    const rows = within(list).getAllByRole("listitem");
    expect(rows.map((row) => row.firstElementChild?.textContent)).toEqual([
      "Fall 20262026-09-01 to 2026-12-20",
      "Spring 20272027-01-11 to 2027-05-15",
    ]);
    fireEvent.click(screen.getByText("Add a semester"));
    const form = screen.getByRole("form", {
      name: "Add a semester to 2026-27",
    });
    // Fall and Spring exist, so only Summer is left to add.
    const term = within(form).getByLabelText("Semester");
    expect(
      within(term)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["Summer"]);
    fireEvent.change(within(form).getByLabelText("First day"), {
      target: { value: "2027-06-01" },
    });
    fireEvent.change(within(form).getByLabelText("Last day"), {
      target: { value: "2027-08-15" },
    });
    fireEvent.click(within(form).getByRole("button", { name: "Add semester" }));

    await waitFor(() =>
      expect(
        calls.some((call) => call.key === "POST /api/v1/admin/semesters"),
      ).toBe(true),
    );
    const created = calls.find(
      (call) => call.key === "POST /api/v1/admin/semesters",
    );
    expect(header(created?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(JSON.parse(String(created?.init?.body))).toEqual({
      academic_period_id: "y2026",
      term: "SUMMER",
      starts_on: "2027-06-01",
      ends_on: "2027-08-15",
    });
  });
});
