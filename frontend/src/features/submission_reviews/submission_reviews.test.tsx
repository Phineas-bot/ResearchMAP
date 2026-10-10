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
  view_url: "/api/v1/submission-versions/v1/view" as string | null,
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
    similarity: {
      status: "AVAILABLE",
      reason: null,
      report_id: "similarity-1",
      run_status: "COMPLETE",
      corpus_version_id: "corpus-1",
      corpus_definition: "faculty-submitted-active-chunks-v1",
      corpus_digest: "b".repeat(64),
      algorithm_version: "submission-chunk-cosine-v1",
      configuration_digest: "c".repeat(64),
      exclusions: { target_version: 1, same_document_versions: 0 },
      matches: [],
    },
    ai_risk: { status: "UNAVAILABLE", reason: "NOT_IMPLEMENTED" },
  },
  decisions: [],
  allowed_outcomes: ["APPROVE", "REQUEST_CORRECTIONS", "ESCALATE"],
};

const similarityReports = {
  submission_version_id: source.id,
  advisory: "HUMAN_REVIEW_EVIDENCE_NOT_MISCONDUCT_DECISION",
  items: [
    {
      id: "similarity-1",
      submission_version_id: source.id,
      processing_run_id: "processing-1",
      corpus: {
        id: "corpus-1",
        definition: "faculty-submitted-active-chunks-v1",
        digest: "b".repeat(64),
        exclusions: { target_version: 1, same_document_versions: 0 },
        created_at: "2026-09-30T10:00:00Z",
      },
      index_version_id: "index-1",
      rerun_of_report_id: null,
      status: "COMPLETE",
      algorithm_version: "submission-chunk-cosine-v1",
      configuration: { score_threshold: null, maximum_matches: 20 },
      configuration_digest: "c".repeat(64),
      input_digest: "d".repeat(64),
      failure: null,
      queued_at: "2026-09-30T10:00:00Z",
      started_at: "2026-09-30T10:01:00Z",
      completed_at: "2026-09-30T10:02:00Z",
      runtime_ms: 60000,
      can_rerun: true,
      matches: [
        {
          ordinal: 1,
          score: 0.87,
          target_chunk_id: "target-chunk-1",
          source_chunk_id: "source-chunk-1",
          source_submission_version_id: "source-version-1",
          target_coordinates: {
            source_kind: "pdf_page",
            page_number: 2,
            start_offset: 10,
            end_offset: 42,
            chunk_ordinal: 2,
          },
          source_coordinates: {
            source_kind: "pdf_page",
            page_number: 4,
            start_offset: 6,
            end_offset: 38,
            chunk_ordinal: 4,
          },
          target_excerpt: "Target microgrid methods excerpt.",
          source_excerpt: "Source microgrid methods excerpt.",
          target_file_url: "/api/v1/submission-versions/target/file",
          source_file_url: "/api/v1/submission-versions/source/file",
        },
      ],
    },
  ],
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
      [`GET /api/v1/submission-versions/${source.id}/similarity-reports`]: () =>
        json(200, similarityReports),
      [`POST /api/v1/submission-versions/${source.id}/similarity-runs`]: () =>
        json(202, {
          ...similarityReports.items[0],
          id: "similarity-2",
          status: "QUEUED",
          rerun_of_report_id: "similarity-1",
          completed_at: null,
          matches: [],
          can_rerun: false,
        }),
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
    expect(screen.getAllByText("Unavailable")).toHaveLength(1);
    expect(
      await screen.findByText(/Evidence for human review only/),
    ).toBeVisible();
    expect(screen.getByText("Target microgrid methods excerpt.")).toBeVisible();
    expect(screen.getByText("Source microgrid methods excerpt.")).toBeVisible();
    expect(
      screen.getByRole("link", { name: "Open source file" }),
    ).toHaveAttribute("href", "/api/v1/submission-versions/source/file");
    // The reviewer reads the exact PDF in the browser, or downloads it (RM-103).
    const viewed = screen.getByRole("link", {
      name: "View the submitted file (opens in a new tab)",
    });
    expect(viewed).toHaveAttribute(
      "href",
      "/api/v1/submission-versions/v1/view",
    );
    expect(viewed).toHaveAttribute("target", "_blank");
    expect(screen.getByRole("link", { name: "Download" })).toHaveAttribute(
      "href",
      "/api/v1/submission-versions/v1/file",
    );
    expect(screen.queryByText(/^combined score$/i)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Run again" }));
    await screen.findByText("Similarity run queued");
    const rerunPost = calls.find((call) =>
      call.key.endsWith("/similarity-runs"),
    );
    expect(header(rerunPost?.init, "Idempotency-Key")).toBeTruthy();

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
