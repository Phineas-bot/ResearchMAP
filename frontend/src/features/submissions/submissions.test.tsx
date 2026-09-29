import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  type Handler,
  header,
  json,
  me,
  mockApi,
  renderAt,
} from "../../test/api";
import { researchWork, workflowAt } from "../../test/workflows";
import type { OutputList, ResearchOutput, Submission } from "./api";

const researcher = () => json(200, me());

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function submission(overrides: Partial<Submission> = {}): Submission {
  return {
    id: "s1",
    research_work_id: "w1",
    requirement: { code: "DRAFT_REPORT", label: "Draft report" },
    stage: { code: "DRAFT_SUBMISSION", name: "Draft submission" },
    state: "UPCOMING",
    submitted_at: null,
    corrections_from: null,
    is_next: false,
    file_attached: false,
    ...overrides,
  };
}

const dataset: ResearchOutput = {
  id: "o1",
  research_work_id: "w1",
  output_type: "DATASET",
  title: "Occupancy dataset",
  description: "Hourly counts per room.",
  created_by: { id: "u1", display_name: "Rui Researcher" },
  created_at: "2026-09-28T10:00:00Z",
};

const allowed: OutputList["allowed_types"] = [
  "ARTICLE",
  "SOFTWARE",
  "DATASET",
  "POSTER",
  "PRESENTATION",
];

function page(routes: Record<string, Handler | Handler[]>) {
  return mockApi({
    "GET /api/v1/me": researcher,
    "GET /api/v1/research-works/w1": () => json(200, researchWork()),
    "GET /api/v1/research-works/w1/workflow": () =>
      json(200, workflowAt("SUPERVISOR_REVIEW")),
    ...routes,
  });
}

describe("Deliverables", () => {
  it("shows each requirement's state and marks the next deliverable", async () => {
    page({
      "GET /api/v1/research-works/w1/submissions": () =>
        json(200, {
          prepared: true,
          items: [
            submission({
              state: "CORRECTIONS_REQUESTED",
              submitted_at: "2026-09-27T10:00:00Z",
              corrections_from: "Supervisor review",
              is_next: true,
            }),
            submission({
              id: "s2",
              requirement: { code: "FINAL_REPORT", label: "Final report" },
              stage: { code: "FINAL_SUBMISSION", name: "Final submission" },
            }),
          ],
        }),
    });
    renderAt("/research-works/w1");

    const list = await screen.findByRole("list", {
      name: "Required submissions",
    });
    const [draft, final] = within(list).getAllByRole("listitem");
    expect(draft).toHaveTextContent("Draft report");
    expect(draft).toHaveTextContent("Next deliverable");
    expect(draft).toHaveTextContent(
      "Corrections requested at Supervisor review",
    );
    expect(final).toHaveTextContent("Upcoming, due at Final submission");
    expect(final).not.toHaveTextContent("Next deliverable");
  });

  it("never implies a file exists for a submitted requirement", async () => {
    page({
      "GET /api/v1/research-works/w1/submissions": () =>
        json(200, {
          prepared: true,
          items: [
            submission({
              state: "SUBMITTED",
              submitted_at: "2026-09-27T10:00:00Z",
            }),
          ],
        }),
    });
    renderAt("/research-works/w1");

    const list = await screen.findByRole("list", {
      name: "Required submissions",
    });
    expect(list).toHaveTextContent("Submitted — no file attached");
  });

  it("says requirements are being prepared until the worker has created them", async () => {
    page({
      "GET /api/v1/research-works/w1/submissions": () =>
        json(200, { prepared: false, items: [] }),
    });
    renderAt("/research-works/w1");

    expect(
      await screen.findByText("Requirements are being prepared."),
    ).toBeVisible();
  });
});

describe("Outputs", () => {
  it("adds an output of an allowed type with an idempotency key", async () => {
    const calls = page({
      "GET /api/v1/research-works/w1/outputs": [
        () =>
          json(200, { items: [], allowed_types: allowed, can_create: true }),
        () =>
          json(200, {
            items: [dataset],
            allowed_types: allowed,
            can_create: true,
          }),
      ],
      "POST /api/v1/research-works/w1/outputs": () => json(201, dataset),
    });
    renderAt("/research-works/w1");

    const section = await screen.findByRole("region", { name: "Outputs" });
    fireEvent.click(
      await within(section).findByRole("button", { name: "Add output" }),
    );
    const type = within(section).getByRole("combobox", { name: /Type/ });
    expect(
      within(type)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual([
      "Choose a type",
      "Article",
      "Software",
      "Dataset",
      "Poster",
      "Presentation",
    ]);
    fireEvent.change(type, { target: { value: "DATASET" } });
    fireEvent.change(within(section).getByRole("textbox", { name: "Title" }), {
      target: { value: "Occupancy dataset" },
    });
    fireEvent.click(
      within(section).getByRole("button", { name: "Add output" }),
    );

    expect(
      await within(section).findByRole("list", { name: "Outputs" }),
    ).toHaveTextContent("Occupancy datasetDataset");
    const post = calls.find((call) => call.key.startsWith("POST"));
    expect(header(post?.init, "Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      output_type: "DATASET",
      title: "Occupancy dataset",
      description: null,
    });
  });

  it("checks the form before sending anything", async () => {
    const calls = page({
      "GET /api/v1/research-works/w1/outputs": () =>
        json(200, { items: [], allowed_types: allowed, can_create: true }),
    });
    renderAt("/research-works/w1");

    const section = await screen.findByRole("region", { name: "Outputs" });
    fireEvent.click(
      await within(section).findByRole("button", { name: "Add output" }),
    );
    fireEvent.click(
      within(section).getByRole("button", { name: "Add output" }),
    );

    const summary = await screen.findByRole("alert");
    expect(summary).toHaveTextContent("Choose a type.");
    expect(summary).toHaveTextContent("Enter a title.");
    expect(calls.some((call) => call.key.startsWith("POST"))).toBe(false);
  });

  it("shows outputs read-only to people who can't add them", async () => {
    page({
      "GET /api/v1/research-works/w1/outputs": () =>
        json(200, {
          items: [dataset],
          allowed_types: allowed,
          can_create: false,
        }),
    });
    renderAt("/research-works/w1");

    const section = await screen.findByRole("region", { name: "Outputs" });
    expect(await within(section).findByText("Occupancy dataset")).toBeVisible();
    expect(within(section).queryByRole("button")).toBeNull();
    expect(section).toHaveTextContent(
      "Publishing one needs a separate approval.",
    );
  });
});
