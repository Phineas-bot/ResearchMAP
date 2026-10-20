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

const location = (page: number) => ({
  page_number: page,
  start_offset: 0,
  end_offset: 120,
});

function pair(
  ordinal: number,
  label: "verbatim" | "paraphrase" | "related_topic",
  target: string,
  sourceText: string,
  extra: Record<string, unknown> = {},
) {
  return {
    ordinal,
    label,
    word_overlap: label === "verbatim" ? 0.94 : 0.12,
    cosine: 0.8,
    confirmation_score: label === "paraphrase" ? 0.93 : null,
    entailment_score: label === "paraphrase" ? 0.88 : null,
    target_language: "en",
    source_language: "en",
    target_text: target,
    source_text: sourceText,
    target_location: location(12),
    source_location: location(41),
    source_submission_version_id: `source-${ordinal}`,
    target_file_url: "/api/v1/submission-versions/target/file",
    source_file_url: `/api/v1/submission-versions/source-${ordinal}/file`,
    explanation: null,
    ...extra,
  };
}

const paraphraseReports = {
  ...similarityReports,
  items: [
    {
      ...similarityReports.items[0],
      id: "similarity-2",
      rerun_of_report_id: "similarity-1",
      algorithm_version: "submission-paraphrase-v2",
      configuration: {
        thresholds: {
          verbatim_overlap: 0.7,
          paraphrase_score: 0.5,
          entailment_score: 0.5,
          related_cosine: 0.5,
        },
      },
      runtime_ms: 41000,
      matches: [],
      coverage: 0.23,
      coverage_by_label: { verbatim: 0.09, paraphrase: 0.14 },
      compared_characters: 52000,
      stage_timings: { target_pieces: 212 },
      sources: [
        {
          research_work_id: "work-a",
          title: "Occupancy-driven heating control in lecture halls",
          research_type: "BSC_PROJECT",
          same_research_work: false,
          strongest_label: "verbatim",
          coverage: 0.17,
          pair_count: 9,
          pairs: [
            pair(
              1,
              "verbatim",
              "Occupancy sensors were used to schedule heating.",
              "Occupancy sensors were used to schedule the heating.",
              {
                explanation: {
                  status: "COMPLETE",
                  text: "Both passages report the same heating result.",
                  citations: ["a", "b"],
                  unavailable_reason: null,
                  provider: "fake-local",
                  model: "gemini-flash",
                  policy_version: "v1",
                  egress: "approved_external",
                  created_at: "2026-10-11T09:14:00Z",
                  advisory: "AI_EXPLANATION_ADVISORY_ONLY",
                },
              },
            ),
          ],
        },
        {
          research_work_id: "work-b",
          title: "SMS reminders at a district hospital",
          research_type: "MASTERS_THESIS",
          same_research_work: false,
          strongest_label: "paraphrase",
          coverage: 0.06,
          pair_count: 1,
          pairs: [
            pair(
              2,
              "paraphrase",
              "An SMS reminder halved missed consultations.",
              "Un rappel par SMS a réduit les consultations manquées.",
              { source_language: "fr" },
            ),
          ],
        },
        {
          research_work_id: "work-c",
          title: "Moto-taxi GPS traces in Douala",
          research_type: "BSC_PROJECT",
          same_research_work: false,
          strongest_label: "related_topic",
          coverage: 0,
          pair_count: 1,
          pairs: [
            pair(3, "related_topic", "Traffic grows.", "Roads are busy."),
          ],
        },
      ],
    },
    similarityReports.items[0],
  ],
};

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
    // Asking the thesis sits beside the evidence, never inside it (RM-119).
    expect(
      await within(
        screen.getByRole("region", { name: "Ask this thesis" }),
      ).findByText(/Asking is turned off on this site/),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(
        /It is not a finding of plagiarism or misconduct/,
      ),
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

  it("shows a paraphrase report by source project with labelled pairs (RM-106)", async () => {
    page({
      [`GET /api/v1/submission-reviews/${review.id}`]: () => json(200, detail),
      [`GET /api/v1/submission-versions/${source.id}/similarity-reports`]: () =>
        json(200, paraphraseReports),
    });
    renderAt(`/research-reviews/${review.id}`);

    expect(await screen.findByText("23%")).toBeVisible();
    expect(
      screen.getByText(
        "of the compared text matches other projects you can see",
      ),
    ).toBeVisible();
    expect(
      screen.getByRole("img", { name: "9% verbatim, 14% paraphrase" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/212 passages compared · 3 source projects/),
    ).toBeVisible();

    const sources = within(
      screen.getByRole("list", { name: "Source projects" }),
    );
    const rows = sources.getAllByRole("listitem", { name: undefined });
    expect(rows[0]).toHaveTextContent(
      "Occupancy-driven heating control in lecture halls",
    );
    expect(rows[0]).toHaveTextContent("Covers 17% of the compared text");
    expect(rows[0]).toHaveTextContent("9 pairs, 1 shown");
    expect(rows[0]).toHaveTextContent("BSc project");
    // Shared words are marked in a verbatim pair.
    const verbatim = screen.getByRole("region", {
      name: "This submission, pair 1",
    });
    expect(within(verbatim).getAllByText("Occupancy")[0].tagName).toBe("MARK");
    expect(
      screen.getByText("Both passages report the same heating result."),
    ).toBeVisible();
    expect(screen.getByText("Translated · French source")).toBeInTheDocument();
    expect(screen.getByText("Not counted in coverage")).toBeInTheDocument();
    expect(
      screen.getAllByRole("link", { name: "Open in the file" })[0],
    ).toHaveAttribute(
      "href",
      "/api/v1/submission-versions/target/file#page=12",
    );
    expect(
      screen.getByText(
        /Paraphrase: confirmed ≥ 0.50 and the source passage implies this submission's ≥ 0.50 \(one direction/,
      ),
    ).toBeInTheDocument();
    // The earlier chunk report stays in the history, marked as the earlier method.
    expect(screen.getByText("Earlier method")).toBeInTheDocument();
  });
});
