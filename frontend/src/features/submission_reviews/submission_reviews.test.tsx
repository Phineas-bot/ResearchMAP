import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { header, json, me, mockApi, renderAt, role } from "../../test/api";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const reviewer = role("supervisor", "Supervisor", "a-supervisor");
const source = {
  id: "00000000-0000-0000-0000-000000000001",
  submission_id: "00000000-0000-0000-0000-000000000002",
  version_number: 1,
  filename: "draft-report.pdf",
  media_type: "application/pdf",
  size_bytes: 4096,
  sha256: "a".repeat(64),
  submitted_at: "2026-09-30T10:00:00Z",
  file_url: "/api/v1/submission-versions/v1/file",
};
const review = {
  id: "00000000-0000-0000-0000-000000000003",
  status: "OPEN",
  research_work: {
    id: "00000000-0000-0000-0000-000000000004",
    title: "Campus energy study",
    research_type: "BSC_PROJECT",
  },
  workflow: {
    instance_id: "00000000-0000-0000-0000-000000000005",
    revision: 2,
    stage: "SUPERVISOR_REVIEW",
    responsible_role: "supervisor",
  },
  source_version: source,
  can_decide: true,
  created_at: "2026-09-30T10:00:00Z",
};
const detail = {
  ...review,
  evidence: {
    compliance: {
      status: "PENDING",
      reason: null,
      run_id: "00000000-0000-0000-0000-000000000006",
      run_status: "QUEUED",
      standard_version_id: null,
      findings: [],
    },
    similarity: { status: "UNAVAILABLE", reason: "NOT_IMPLEMENTED" },
    ai_risk: { status: "UNAVAILABLE", reason: "NOT_IMPLEMENTED" },
  },
  decisions: [],
  allowed_outcomes: ["APPROVE", "REQUEST_CORRECTIONS", "ESCALATE"],
};

function page(routes: Record<string, () => Response>) {
  return mockApi({
    "GET /api/v1/me": () =>
      json(
        200,
        me({
          active_role: reviewer,
          roles: [reviewer],
          capabilities: ["workspace.supervision"],
        }),
      ),
    ...routes,
  });
}

describe("submission review workspace", () => {
  it("lists exact submitted versions and opens the evidence review", async () => {
    page({
      "GET /api/v1/submission-reviews": () => json(200, { items: [review] }),
    });
    renderAt("/research-reviews");

    expect(
      await screen.findByRole("heading", { name: "Research review queue" }),
    ).toBeVisible();
    await screen.findByText("draft-report.pdf");
    const row = within(
      screen.getByRole("list", { name: "Research submissions to review" }),
    ).getByRole("listitem");
    expect(row).toHaveTextContent("Campus energy study");
    expect(row).toHaveTextContent("draft-report.pdf");
    expect(
      within(row).getByRole("link", { name: "Review evidence" }),
    ).toHaveAttribute("href", `/research-reviews/${review.id}`);
  });

  it("keeps evidence separate and records an idempotent decision", async () => {
    const calls = page({
      [`GET /api/v1/submission-reviews/${review.id}`]: () => json(200, detail),
      [`POST /api/v1/submission-reviews/${review.id}/decisions`]: () =>
        json(201, {
          id: "decision-1",
          review_case_id: review.id,
          sequence: 1,
          outcome: "APPROVE",
          rationale: "The evidence supports progression to the next stage.",
          actor_user_id: "u1",
          actor_role: "supervisor",
          source_version_id: source.id,
          workflow_transition: "RECOMMEND_FINAL_SUBMISSION",
          workflow_revision_before: 2,
          workflow_revision_after: 3,
          evidence_snapshot: {},
          decided_at: "2026-09-30T11:00:00Z",
        }),
    });
    renderAt(`/research-reviews/${review.id}`);

    expect(
      await screen.findByRole("heading", { name: "Compliance" }),
    ).toBeVisible();
    expect(screen.getByRole("heading", { name: "Similarity" })).toBeVisible();
    expect(
      screen.getByRole("heading", { name: "AI-risk signals" }),
    ).toBeVisible();
    expect(screen.getAllByText("Unavailable")).toHaveLength(2);
    expect(screen.queryByText(/^combined score$/i)).toBeNull();

    fireEvent.click(screen.getByRole("radio", { name: "Approve" }));
    fireEvent.change(screen.getByLabelText("Rationale"), {
      target: { value: "The evidence supports progression to the next stage." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Record approval" }));

    await screen.findByText("Decision recorded");
    const post = calls.find((call) => call.key.endsWith("/decisions"));
    expect(header(post?.init, "Idempotency-Key")).toBeTruthy();
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      outcome: "APPROVE",
      rationale: "The evidence supports progression to the next stage.",
      workflow_revision: 2,
    });
  });
});
