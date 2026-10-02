import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { header, json, me, mockApi, renderAt, role } from "../../test/api";
import { seriousViolations } from "../../test/axe";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const output = {
  id: "o1",
  research_work_id: "w1",
  output_type: "DATASET",
  title: "Campus occupancy dataset",
  description: "Hourly occupancy counts from the approved study.",
  created_by: { id: "u1", display_name: "Rui Researcher" },
  created_at: "2026-09-30T10:00:00Z",
};
const sourceVersion = {
  id: "v1",
  submission_id: "s1",
  version_number: 2,
  original_filename: "approved-report.pdf",
  media_type: "application/pdf",
  size_bytes: 4096,
  sha256: "a".repeat(64),
  uploaded_by: { id: "u1", display_name: "Rui Researcher" },
  uploaded_at: "2026-09-30T10:00:00Z",
  scan_status: "CLEAN",
  scan_unavailable: false,
  submitted: true,
  can_download: true,
};
const request = {
  id: "pr1",
  state: "PENDING",
  output: {
    id: output.id,
    title: output.title,
    output_type: output.output_type,
  },
  research_work: {
    id: "w1",
    research_type: "BSC_PROJECT",
    faculty: "Faculty of Science",
    department: "Computer Science",
  },
  requested_by: { id: "u1", display_name: "Rui Researcher" },
  requested_at: "2026-10-01T10:00:00Z",
  metadata_fields: [
    "TITLE",
    "PUBLIC_SUMMARY",
    "RESEARCH_TYPE",
    "OUTPUT_TYPE",
    "FACULTY",
    "DEPARTMENT",
  ],
  public_summary: "An approved public summary.",
  rights_basis: "The team owns this dataset and permits institutional release.",
  eligibility: {
    eligible: true,
    work_status: "completed",
    reason: "ELIGIBLE_COMPLETED_OR_ARCHIVED",
  },
  file_intent: {
    full_text_permission: true,
    source_submission_version: {
      id: sourceVersion.id,
      version_number: sourceVersion.version_number,
      original_filename: sourceVersion.original_filename,
      media_type: sourceVersion.media_type,
      sha256: sourceVersion.sha256,
      scan_status: "CLEAN",
    },
  },
  embargo: { scope: "NONE", until: null },
  decision: null,
  publication_record: null,
};

function researcher(routes: Parameters<typeof mockApi>[0]) {
  return mockApi({
    "GET /api/v1/me": () => json(200, me()),
    ...routes,
  });
}

function faculty(routes: Parameters<typeof mockApi>[0]) {
  const assignment = {
    ...role(
      "faculty_administrator",
      "Faculty Administrator / Dean",
      "a-faculty",
    ),
    scope: {
      level: "faculty" as const,
      faculty: { id: "science", code: "SCI", name: "Faculty of Science" },
      department: null,
    },
  };
  return mockApi({
    "GET /api/v1/me": () =>
      json(
        200,
        me({
          active_role: assignment,
          roles: [assignment],
          capabilities: ["workspace.faculty"],
        }),
      ),
    ...routes,
  });
}

describe("governed publication", () => {
  it("records explicit metadata and an exact clean full-text source", async () => {
    const calls = researcher({
      [`GET /api/v1/research-outputs/${output.id}`]: () => json(200, output),
      "GET /api/v1/research-works/w1/submissions": () =>
        json(200, {
          prepared: true,
          items: [
            {
              id: "s1",
              research_work_id: "w1",
              requirement: { code: "FINAL", label: "Final report" },
              stage: { code: "FINAL", name: "Final" },
              state: "SUBMITTED",
              submitted_at: sourceVersion.uploaded_at,
              corrections_from: null,
              is_next: false,
              can_upload: false,
              submitted_version_id: sourceVersion.id,
              submittable_version_id: null,
              versions: [sourceVersion],
            },
          ],
          upload_policy: {
            max_bytes: 52428800,
            allowed_types: ["pdf", "docx"],
          },
        }),
      [`POST /api/v1/research-outputs/${output.id}/publication-requests`]: () =>
        json(201, request),
    });
    renderAt(`/research-outputs/${output.id}/publication-request`);

    await screen.findByRole("heading", { name: "Request publication" });
    fireEvent.change(
      await screen.findByRole("textbox", { name: "Public summary" }),
      {
        target: { value: "An approved public summary." },
      },
    );
    fireEvent.change(screen.getByLabelText("Rights basis"), {
      target: {
        value: "The team owns this dataset and permits institutional release.",
      },
    });
    fireEvent.click(
      screen.getByRole("checkbox", {
        name: "Permit publication of one exact full-text file",
      }),
    );
    fireEvent.change(screen.getByLabelText("Exact clean source version"), {
      target: { value: sourceVersion.id },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Request publication" }),
    );

    await screen.findByText("Publication request recorded");
    expect(await seriousViolations()).toEqual([]);
    const post = calls.find((call) =>
      call.key.endsWith("/publication-requests"),
    );
    expect(header(post?.init, "Idempotency-Key")).toBeTruthy();
    expect(JSON.parse(String(post?.init?.body))).toMatchObject({
      metadata_fields: request.metadata_fields,
      public_summary: request.public_summary,
      rights_basis: request.rights_basis,
      full_text_permission: true,
      source_submission_version_id: sourceVersion.id,
      embargo: { scope: "NONE", until: null },
    });
  });

  it("shows only faculty-scoped queue evidence with an accessible row", async () => {
    faculty({
      "GET /api/v1/publication-requests": (_init, url) => {
        expect(url.searchParams.get("state")).toBe("PENDING");
        return json(200, { items: [request] });
      },
    });
    renderAt("/publication-requests");

    await screen.findByRole("heading", { name: "Publication requests" });
    const row = within(
      await screen.findByRole("list", { name: "Publication requests" }),
    ).getByRole("listitem");
    expect(row).toHaveTextContent("Campus occupancy dataset");
    expect(row).toHaveTextContent("Metadata + full text");
    expect(
      within(row).getByRole("link", { name: "Review request" }),
    ).toHaveAttribute("href", "/publication-requests/pr1");
    expect(await seriousViolations()).toEqual([]);
  });

  it("records an idempotent terminal rejection without claiming publication", async () => {
    const calls = faculty({
      [`GET /api/v1/publication-requests/${request.id}`]: () =>
        json(200, request),
      [`POST /api/v1/publication-requests/${request.id}/decisions`]: () =>
        json(201, {
          request: { ...request, state: "REJECTED" },
          decision: {
            id: "pd1",
            outcome: "REJECTED",
            rationale:
              "The rights evidence does not permit public distribution.",
            decided_by: { id: "u2", display_name: "Faculty Dean" },
            decided_as_role: "faculty_administrator",
            decided_at: "2026-10-01T11:00:00Z",
          },
          publication_record: null,
        }),
    });
    renderAt(`/publication-requests/${request.id}`);

    await screen.findByRole("heading", {
      name: "Rights, file intent and embargo",
    });
    expect(screen.getByText(sourceVersion.sha256)).toBeVisible();
    fireEvent.click(screen.getByRole("radio", { name: "Reject" }));
    fireEvent.change(screen.getByLabelText("Rationale"), {
      target: {
        value: "The rights evidence does not permit public distribution.",
      },
    });
    fireEvent.click(screen.getByRole("button", { name: "Reject publication" }));

    await screen.findByText("Publication decision recorded");
    expect(await seriousViolations()).toEqual([]);
    const post = calls.find((call) => call.key.endsWith("/decisions"));
    expect(header(post?.init, "Idempotency-Key")).toBeTruthy();
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      outcome: "REJECTED",
      rationale: "The rights evidence does not permit public distribution.",
    });
    expect(screen.queryByText(/public identifier/i)).toBeNull();
  });
});
