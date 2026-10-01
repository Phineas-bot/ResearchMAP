import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { json, me, mockApi, problem, renderAt, role } from "../../test/api";
import { seriousViolations } from "../../test/axe";

const coordinatorRole = role(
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

const options = {
  recorded_year: [{ key: "2026", label: "2026" }],
  department: [{ key: "cs", label: "Computer Science" }],
  research_type: [{ key: "BSC_PROJECT", label: "BSc project" }],
  workflow_status: [{ key: "active", label: "Active" }],
  research_area: [{ key: "area-1", label: "Resilient systems" }],
  technology: [{ key: "tech-1", label: "PostgreSQL" }],
  publication_status: [{ key: "INTERNAL_ONLY", label: "Internal only" }],
};

const coverage = {
  metric: {
    id: "research_work_count_v1",
    name: "Recorded research works",
    definition: "Distinct ResearchWorks visible to the active governance role.",
    source: "POSTGRESQL",
    missing_data:
      "Works without a verified area or technology appear as Unclassified.",
  },
  suppression_policy: {
    id: "coverage-suppression-v1",
    minimum_group_size: 5,
    primary_rule: "Small groups expose no count or records.",
    secondary_rule: "One remaining group may also be hidden.",
  },
  visibility: "AUTHORIZED_GOVERNANCE_SCOPE_ONLY",
  dimension: "recorded_year",
  applied_filters: {
    recorded_year: null,
    department_id: null,
    research_type: null,
    workflow_status: null,
    research_area: null,
    technology: null,
    publication_status: null,
  },
  population_total: 5,
  buckets: [
    {
      key: "2026",
      label: "2026",
      count: 5,
      suppression: "VISIBLE",
      drill_down_available: true,
    },
  ],
  filter_options: options,
  as_of: "2026-10-01T12:00:00Z",
  interpretation:
    "Descriptive recorded patterns only. These values do not identify research gaps or quality.",
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("governed research coverage", () => {
  it("shows provenance, safe filters and exact-population drill-down accessibly", async () => {
    const requestedDepartments: Array<string | null> = [];
    mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/analytics/coverage": (_init, url) => {
        requestedDepartments.push(url.searchParams.get("department_id"));
        return json(200, {
          ...coverage,
          dimension: url.searchParams.get("dimension"),
        });
      },
      "GET /api/v1/analytics/coverage/drill-down": () =>
        json(200, {
          metric: coverage.metric,
          visibility: coverage.visibility,
          dimension: "recorded_year",
          bucket: coverage.buckets[0],
          applied_filters: coverage.applied_filters,
          total: 1,
          items: [
            {
              research_work_id: "w1",
              title: "Auditable campus records",
              research_type: "BSC_PROJECT",
              status: "active",
              department_id: "cs",
              department_name: "Computer Science",
              recorded_year: 2026,
              research_work_url: "/research-works/w1",
            },
          ],
          limit: 20,
          offset: 0,
          as_of: coverage.as_of,
        }),
    });

    renderAt("/coverage");

    expect(
      await screen.findByRole("heading", { name: "Research coverage" }),
    ).toBeInTheDocument();
    expect(await screen.findByText(/Source: PostgreSQL/)).toBeInTheDocument();
    expect(screen.getAllByText("5")).toHaveLength(2);
    expect(
      screen.getByText(/do not identify research gaps/),
    ).toBeInTheDocument();
    expect(await seriousViolations()).toEqual([]);

    fireEvent.change(screen.getByLabelText("Department"), {
      target: { value: "cs" },
    });
    await waitFor(() => expect(requestedDepartments).toContain("cs"));

    fireEvent.click(await screen.findByRole("button", { name: "View works" }));
    expect(
      await screen.findByRole("link", { name: "Auditable campus records" }),
    ).toHaveAttribute("href", "/research-works/w1");
  });

  it("never exposes a number or drill-down for suppressed buckets", async () => {
    mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/analytics/coverage": () =>
        json(200, {
          ...coverage,
          population_total: null,
          buckets: [
            {
              key: "2025",
              label: "2025",
              count: null,
              suppression: "PRIMARY",
              drill_down_available: false,
            },
            {
              key: "2026",
              label: "2026",
              count: null,
              suppression: "SECONDARY",
              drill_down_available: false,
            },
          ],
        }),
    });

    renderAt("/coverage");

    expect(
      (await screen.findAllByText("Withheld")).length,
    ).toBeGreaterThanOrEqual(3);
    expect(
      screen.queryByRole("button", { name: "View works" }),
    ).not.toBeInTheDocument();
    expect(screen.getAllByText("Too small to display")).toHaveLength(2);
  });

  it("renders a retryable safe failure", async () => {
    mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/analytics/coverage": () =>
        problem(
          503,
          "coverage_unavailable",
          "Research coverage is temporarily unavailable.",
        ),
    });

    renderAt("/coverage");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Research coverage is temporarily unavailable.",
    );
    expect(
      screen.getByRole("button", { name: "Try again" }),
    ).toBeInTheDocument();
  });
});
