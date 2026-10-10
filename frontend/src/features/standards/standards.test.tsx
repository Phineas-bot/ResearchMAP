import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { type Handler, json, me, mockApi, renderAt } from "../../test/api";
import type { RoleAssignment } from "../identity/api";
import type { StandardVersion } from "./api";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const dean: RoleAssignment = {
  assignment_id: "a-dean",
  role_code: "faculty_administrator",
  role_name: "Faculty Administrator / Dean",
  scope: {
    level: "faculty",
    faculty: { id: "sci", code: "SCI", name: "Faculty of Science" },
    department: null,
  },
  starts_at: "2026-09-01T00:00:00Z",
  ends_at: null,
};

function standard(overrides: Partial<StandardVersion> = {}): StandardVersion {
  return {
    id: "std-1",
    profile_id: "prof-1",
    scope: {
      faculty_id: "sci",
      research_type: "BSC_PROJECT",
      submission_requirement_code: "FINAL_REPORT",
    },
    version: 1,
    status: "VALIDATED",
    rules_schema_version: 1,
    rules: [
      {
        id: "required-section-1",
        type: "REQUIRED_SECTION",
        severity: "ERROR",
        title: "Methodology section",
        section_title: "Methodology",
      },
      {
        id: "max-pdf-page-count-1",
        type: "MAX_PDF_PAGE_COUNT",
        severity: "WARNING",
        title: "Page limit",
        maximum: 60,
      },
    ],
    created_at: "2026-09-01T10:00:00Z",
    updated_at: "2026-09-02T10:00:00Z",
    validated_at: "2026-09-02T10:00:00Z",
    activation: {
      id: "act-1",
      effective_at: "2026-09-03T00:00:00Z",
      rationale: "Approved by the faculty board.",
      activated_at: "2026-09-02T11:00:00Z",
    },
    ...overrides,
  };
}

function page(routes: Record<string, Handler | Handler[]>) {
  return mockApi({
    "GET /api/v1/me": () =>
      json(
        200,
        me({
          active_role: dean,
          roles: [dean],
          capabilities: ["workspace.faculty", "users.read_scoped"],
        }),
      ),
    ...routes,
  });
}

function body(init: RequestInit | undefined): unknown {
  return JSON.parse(String(init?.body));
}

describe("Faculty standards", () => {
  it("shows where each version stands and only offers what it allows", async () => {
    page({
      "GET /api/v1/standard-profiles": () =>
        json(200, {
          items: [
            standard({
              id: "std-3",
              version: 3,
              status: "DRAFT",
              validated_at: null,
              activation: null,
            }),
            standard({
              id: "std-2",
              version: 2,
              activation: {
                id: "act-2",
                effective_at: "2099-01-01T00:00:00Z",
                rationale: "New page limit from next year.",
                activated_at: "2026-09-20T11:00:00Z",
              },
            }),
            standard(),
          ],
        }),
    });
    renderAt("/standards");

    const block = await screen.findByRole("region", {
      name: "BSc project · FINAL_REPORT",
    });
    const [draft, scheduled, current] = [
      ...block.querySelectorAll<HTMLElement>(".standard-version"),
    ];
    expect(draft).toHaveTextContent("Version 3");
    expect(draft).toHaveTextContent("Draft");
    expect(
      within(draft).getByRole("button", { name: "Edit rules" }),
    ).toBeVisible();
    expect(scheduled).toHaveTextContent("Scheduled");
    expect(
      within(scheduled).queryByRole("button", { name: "Activate" }),
    ).toBeNull();
    expect(current).toHaveTextContent("In force");
    expect(current).toHaveTextContent("Approved by the faculty board.");
    expect(current).toHaveTextContent(
      "Required section: A section titled “Methodology” · Error",
    );
    expect(current).toHaveTextContent("Maximum PDF pages: At most 60 pages");
  });

  it("creates a standard with ordered rules of every type", async () => {
    const calls = page({
      "GET /api/v1/standard-profiles": [
        () => json(200, { items: [] }),
        () =>
          json(200, {
            items: [standard({ status: "DRAFT", activation: null })],
          }),
      ],
      "POST /api/v1/standard-profiles": () =>
        json(201, standard({ status: "DRAFT", activation: null })),
    });
    renderAt("/standards");

    fireEvent.click(
      await screen.findByRole("button", { name: "New standard" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Create draft" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("3 problems");

    fireEvent.change(screen.getByLabelText("Submission requirement code"), {
      target: { value: "final_report" },
    });
    fireEvent.change(screen.getByLabelText("Title"), {
      target: { value: "Methodology section" },
    });
    fireEvent.change(screen.getByLabelText("Section title"), {
      target: { value: "Methodology" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add rule" }));
    const [, second] = screen.getAllByRole("group");
    fireEvent.change(within(second).getByLabelText("Check"), {
      target: { value: "MIN_REFERENCE_COUNT" },
    });
    fireEvent.change(within(second).getByLabelText("Title"), {
      target: { value: "Enough references" },
    });
    fireEvent.change(
      within(second).getByLabelText("Minimum number of references"),
      {
        target: { value: "10" },
      },
    );
    fireEvent.click(screen.getByRole("button", { name: "Create draft" }));

    expect(await screen.findByText("Version 1")).toBeVisible();
    const post = calls.find(
      (call) => call.key === "POST /api/v1/standard-profiles",
    );
    expect(body(post?.init)).toEqual({
      faculty_id: "sci",
      research_type: "BSC_PROJECT",
      submission_requirement_code: "FINAL_REPORT",
      rules_schema_version: 1,
      rules: [
        {
          id: "required-section-1",
          type: "REQUIRED_SECTION",
          severity: "WARNING",
          title: "Methodology section",
          section_title: "Methodology",
        },
        {
          id: "min-reference-count-1",
          type: "MIN_REFERENCE_COUNT",
          severity: "WARNING",
          title: "Enough references",
          minimum: 10,
        },
      ],
    });
  });

  it("adds range checks without a severity and sections with other titles", async () => {
    const calls = page({
      "GET /api/v1/standard-profiles": [
        () => json(200, { items: [] }),
        () =>
          json(200, {
            items: [standard({ status: "DRAFT", activation: null })],
          }),
      ],
      "POST /api/v1/standard-profiles": () =>
        json(201, standard({ status: "DRAFT", activation: null })),
    });
    renderAt("/standards");

    fireEvent.click(
      await screen.findByRole("button", { name: "New standard" }),
    );
    fireEvent.change(screen.getByLabelText("Submission requirement code"), {
      target: { value: "FINAL_REPORT" },
    });
    const [first] = screen.getAllByRole("group");
    fireEvent.change(within(first).getByLabelText("Title"), {
      target: { value: "Literature review" },
    });
    fireEvent.change(within(first).getByLabelText("Section title"), {
      target: { value: "Literature Review" },
    });
    fireEvent.change(within(first).getByLabelText("Other titles (optional)"), {
      target: { value: "Related Work, State of the Art" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add rule" }));
    const [, second] = screen.getAllByRole("group");
    fireEvent.change(within(second).getByLabelText("Check"), {
      target: { value: "ABSTRACT_WORD_COUNT" },
    });
    expect(within(second).queryByLabelText("Severity")).toBeNull();
    expect(second).toHaveTextContent(
      "Below the minimum fails as an error; above the maximum fails as a warning.",
    );
    fireEvent.change(within(second).getByLabelText("Title"), {
      target: { value: "Abstract length" },
    });
    fireEvent.change(within(second).getByLabelText("Minimum (optional)"), {
      target: { value: "300" },
    });
    fireEvent.change(within(second).getByLabelText("Maximum (optional)"), {
      target: { value: "150" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create draft" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Rule 2's maximum must be at least its minimum.",
    );
    expect(calls.some((call) => call.key.startsWith("POST"))).toBe(false);

    fireEvent.change(within(second).getByLabelText("Minimum (optional)"), {
      target: { value: "150" },
    });
    fireEvent.change(within(second).getByLabelText("Maximum (optional)"), {
      target: { value: "" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create draft" }));

    expect(await screen.findByText("Version 1")).toBeVisible();
    const post = calls.find(
      (call) => call.key === "POST /api/v1/standard-profiles",
    );
    expect((body(post?.init) as { rules: unknown }).rules).toEqual([
      {
        id: "required-section-1",
        type: "REQUIRED_SECTION",
        severity: "WARNING",
        title: "Literature review",
        section_title: "Literature Review",
        alternatives: ["Related Work", "State of the Art"],
      },
      {
        id: "abstract-word-count-1",
        type: "ABSTRACT_WORD_COUNT",
        title: "Abstract length",
        minimum: 150,
      },
    ]);
  });

  it("shows a server validation error beside the rule field it names", async () => {
    page({
      "GET /api/v1/standard-profiles": () => json(200, { items: [] }),
      "POST /api/v1/standard-profiles": () =>
        json(422, {
          error: {
            code: "validation_failed",
            message: "The request contains invalid fields.",
            details: {
              field_errors: [
                {
                  field: "body.rules.1.ABSTRACT_WORD_COUNT.minimum",
                  message: "Input should be less than or equal to 1000000",
                },
              ],
            },
            request_id: "req-1",
          },
        }),
    });
    renderAt("/standards");

    fireEvent.click(
      await screen.findByRole("button", { name: "New standard" }),
    );
    fireEvent.change(screen.getByLabelText("Submission requirement code"), {
      target: { value: "FINAL_REPORT" },
    });
    const [first] = screen.getAllByRole("group");
    fireEvent.change(within(first).getByLabelText("Title"), {
      target: { value: "Abstract present" },
    });
    fireEvent.change(within(first).getByLabelText("Section title"), {
      target: { value: "Abstract" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add rule" }));
    const [, second] = screen.getAllByRole("group");
    fireEvent.change(within(second).getByLabelText("Check"), {
      target: { value: "ABSTRACT_WORD_COUNT" },
    });
    fireEvent.change(within(second).getByLabelText("Title"), {
      target: { value: "Abstract length" },
    });
    fireEvent.change(within(second).getByLabelText("Minimum (optional)"), {
      target: { value: "150" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create draft" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Input should be less than or equal to 1000000",
    );
    expect(
      within(second).getByLabelText("Minimum (optional)"),
    ).toHaveAccessibleDescription(
      /Input should be less than or equal to 1000000/,
    );
  });

  it("activates a validated version from a future time read as UTC", async () => {
    const calls = page({
      "GET /api/v1/standard-profiles": () =>
        json(200, { items: [standard({ activation: null })] }),
      "POST /api/v1/standard-versions/std-1/activations": () =>
        json(201, {
          id: "act-1",
          effective_at: "2099-01-01T09:30:00Z",
          rationale: "Approved by the faculty board.",
          activated_at: "2026-09-29T10:00:00Z",
        }),
    });
    renderAt("/standards");

    fireEvent.click(await screen.findByRole("button", { name: "Activate" }));
    fireEvent.change(screen.getByLabelText("Applies from (UTC)"), {
      target: { value: "2020-01-01T09:30" },
    });
    fireEvent.change(screen.getByLabelText("Rationale"), {
      target: { value: "Approved by the faculty board." },
    });
    const form = screen.getByRole("button", { name: "Activate" });
    fireEvent.click(form);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Activation can't be backdated",
    );

    fireEvent.change(screen.getByLabelText("Applies from (UTC)"), {
      target: { value: "2099-01-01T09:30" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Activate" }));
    await vi.waitFor(() =>
      expect(calls.some((call) => call.key.startsWith("POST"))).toBe(true),
    );
    const post = calls.find((call) => call.key.startsWith("POST"));
    expect(body(post?.init)).toEqual({
      effective_at: "2099-01-01T09:30:00.000Z",
      rationale: "Approved by the faculty board.",
    });
  });
});
