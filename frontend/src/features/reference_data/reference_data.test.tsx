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
  renderAt,
  role,
  SEMESTERS,
} from "../../test/api";
import type { RoleAssignment } from "../identity/api";
import { listDepartments } from "./api";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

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
const page = <T,>(items: T[]) =>
  json(200, { items, page: 1, page_size: 100, total: items.length });
const science = {
  id: "sci",
  code: "SCI",
  name: "Faculty of Science",
  status: "active",
};
const cs = {
  id: "cs",
  code: "CS",
  name: "Computer Science",
  status: "active",
  faculty_id: "sci",
};
const period = {
  id: "p1",
  code: "2026-27",
  name: "Academic year 2026/27",
  starts_on: "2026-09-01",
  ends_on: "2027-08-31",
  status: "active",
};
const area = {
  id: "a1",
  code: "BUILDING-ENERGY",
  name: "Building energy",
  active: true,
  created_at: "2026-10-06T10:00:00Z",
  verified_works: 8,
};
const organization = {
  "GET /api/v1/me": curator,
  "GET /api/v1/faculties": () => page([science]),
  "GET /api/v1/departments": () => page([cs]),
  "GET /api/v1/academic-periods": () => page([period]),
};

describe("reference data (RM-095)", () => {
  it("lists faculties with their departments and adds a faculty", async () => {
    const calls = mockApi({
      ...organization,
      "POST /api/v1/admin/faculties": () =>
        json(201, {
          id: "eng",
          code: "ENG",
          name: "Engineering",
          status: "active",
        }),
    });
    renderAt("/research-administration");

    const faculty = await screen.findByRole("region", {
      name: "Faculty of Science",
    });
    expect(
      within(faculty).getByRole("list", {
        name: "Departments of Faculty of Science",
      }),
    ).toHaveTextContent("Computer Science");
    expect(
      screen.getByRole("list", { name: "Academic periods" }),
    ).toHaveTextContent("Academic year 2026/27");

    const form = screen.getByRole("form", { name: "Add a faculty" });
    fireEvent.change(within(form).getByLabelText("Code"), {
      target: { value: "eng" },
    });
    fireEvent.click(within(form).getByRole("button", { name: "Add faculty" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent(
      "Fix 2 problems",
    );

    fireEvent.change(within(form).getByLabelText("Code"), {
      target: { value: "ENG" },
    });
    fireEvent.change(within(form).getByLabelText("Name"), {
      target: { value: "Engineering" },
    });
    fireEvent.click(within(form).getByRole("button", { name: "Add faculty" }));

    await waitFor(() =>
      expect(
        calls.some((call) => call.key === "POST /api/v1/admin/faculties"),
      ).toBe(true),
    );
    const post = calls.find(
      (call) => call.key === "POST /api/v1/admin/faculties",
    );
    expect(header(post?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      code: "ENG",
      name: "Engineering",
    });
  });

  it("deactivates a department and explains a refused faculty change", async () => {
    const calls = mockApi({
      ...organization,
      "PATCH /api/v1/admin/departments/cs": () =>
        json(200, { ...cs, status: "inactive" }),
      "PATCH /api/v1/admin/faculties/sci": () =>
        problem(
          409,
          "faculty_has_active_departments",
          "Deactivate the faculty's departments first.",
        ),
    });
    renderAt("/research-administration");

    fireEvent.click(
      await screen.findByRole("button", {
        name: "Deactivate Computer Science",
      }),
    );
    await waitFor(() =>
      expect(
        calls.some((call) => call.key === "PATCH /api/v1/admin/departments/cs"),
      ).toBe(true),
    );
    const patch = calls.find(
      (call) => call.key === "PATCH /api/v1/admin/departments/cs",
    );
    expect(JSON.parse(String(patch?.init?.body))).toEqual({
      status: "inactive",
    });

    fireEvent.click(
      screen.getByRole("button", { name: "Deactivate Faculty of Science" }),
    );
    expect(
      await screen.findByText("Deactivate the faculty's departments first."),
    ).toBeInTheDocument();
  });

  it("curates research areas: shows use, adds, renames and deactivates", async () => {
    const calls = mockApi({
      ...organization,
      "GET /api/v1/admin/taxonomy/research-areas": () =>
        json(200, { items: [area] }),
      "POST /api/v1/admin/taxonomy/research-areas": () =>
        json(201, { ...area, id: "a2", code: "LORAWAN", name: "LoRaWAN" }),
      "PATCH /api/v1/admin/taxonomy/research-areas/a1": () =>
        json(200, { ...area, active: false }),
    });
    renderAt("/research-administration");

    fireEvent.mouseDown(
      await screen.findByRole("tab", { name: "Research areas" }),
    );
    const list = await screen.findByRole("list", { name: "Research areas" });
    expect(list).toHaveTextContent("Building energy");
    expect(list).toHaveTextContent("BUILDING-ENERGY");
    expect(list).toHaveTextContent("8 works");

    const add = screen.getByRole("form", { name: "Add a research area" });
    fireEvent.change(within(add).getByLabelText("Name"), {
      target: { value: "LoRaWAN" },
    });
    fireEvent.click(
      within(add).getByRole("button", { name: "Add research area" }),
    );
    fireEvent.click(
      within(list).getByRole("button", { name: "Deactivate Building energy" }),
    );

    await waitFor(() =>
      expect(
        calls.some(
          (call) =>
            call.key === "PATCH /api/v1/admin/taxonomy/research-areas/a1",
        ),
      ).toBe(true),
    );
    const created = calls.find(
      (call) => call.key === "POST /api/v1/admin/taxonomy/research-areas",
    );
    expect(JSON.parse(String(created?.init?.body))).toEqual({
      name: "LoRaWAN",
    });
    const deactivated = calls.find(
      (call) => call.key === "PATCH /api/v1/admin/taxonomy/research-areas/a1",
    );
    expect(JSON.parse(String(deactivated?.init?.body))).toEqual({
      active: false,
    });
  });

  it("loads every page, so no department is out of reach", async () => {
    const many = Array.from({ length: 101 }, (_, index) => ({
      ...cs,
      id: `d${index}`,
      name: `Department ${index}`,
    }));
    const calls = mockApi({
      "GET /api/v1/departments": (_init, url) => {
        const number = Number(url.searchParams.get("page"));
        return json(200, {
          items: many.slice((number - 1) * 100, number * 100),
          page: number,
          page_size: 100,
          total: many.length,
        });
      },
    });

    const departments = await listDepartments();

    expect(departments.map((department) => department.id)).toEqual(
      many.map((department) => department.id),
    );
    expect(calls).toHaveLength(2);
  });

  it("offers a retry when the organization can't be loaded", async () => {
    mockApi({
      ...organization,
      "GET /api/v1/faculties": [
        () => problem(503, "service_unavailable", "Service unavailable."),
        () => page([science]),
      ],
    });
    renderAt("/research-administration");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The organization couldn't be loaded");
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByRole("region", { name: "Faculty of Science" }),
    ).toBeInTheDocument();
  });

  it("waits for the semesters before offering to manage them (RM-105)", async () => {
    const fall = {
      ...SEMESTERS[1],
      academic_period_id: period.id,
      academic_period_code: period.code,
    };
    mockApi({
      ...organization,
      "GET /api/v1/semesters": [
        () => problem(503, "service_unavailable", "Service unavailable."),
        () => json(200, { items: [fall] }),
      ],
    });
    renderAt("/research-administration");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The organization couldn't be loaded");
    // Never an empty list or the add form while the semesters are unknown.
    expect(screen.queryByText(/No semesters yet/)).toBeNull();
    expect(screen.queryByText("Add a semester")).toBeNull();

    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    const list = await screen.findByRole("list", {
      name: "Semesters of 2026-27",
    });
    const [row] = within(list).getAllByRole("listitem");
    expect(row).toHaveTextContent("Fall 2026");
  });
});
