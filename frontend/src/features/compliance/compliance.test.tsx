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
import type { SubmissionVersion } from "../submissions/api";
import type { ComplianceRun, Finding } from "./api";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function version(
  overrides: Partial<SubmissionVersion> = {},
): SubmissionVersion {
  return {
    id: "v1",
    submission_id: "s1",
    version_number: 1,
    original_filename: "Draft report.pdf",
    media_type: "application/pdf",
    size_bytes: 1_258_291,
    sha256: "3f9a1c2e".padEnd(64, "0"),
    uploaded_by: { id: "u1", display_name: "Rui Researcher" },
    uploaded_at: "2026-09-28T10:00:00Z",
    scan_status: "CLEAN",
    scan_unavailable: false,
    submitted: true,
    can_download: true,
    ...overrides,
  };
}

function finding(overrides: Partial<Finding> = {}): Finding {
  return {
    ordinal: 1,
    rule_id: "required-methodology",
    rule_type: "REQUIRED_SECTION",
    title: "Methodology section",
    severity: "ERROR",
    outcome: "PASS",
    expected_value: { section_title: "Methodology" },
    actual_value: { matched: true },
    evidence: {
      source: "RM-032",
      validation_state: "UNVERIFIED",
      spans: [
        {
          ordinal: 2,
          page_number: 2,
          start_offset: 0,
          end_offset: 11,
          validation_state: "UNVERIFIED",
        },
      ],
    },
    advisory_evidence: true,
    ...overrides,
  };
}

function run(overrides: Partial<ComplianceRun> = {}): ComplianceRun {
  return {
    id: "run-1",
    submission_version_id: "v1",
    standard_version_id: "std-1",
    retry_of_run_id: null,
    run_kind: "SUBMITTED",
    status: "COMPLETE",
    binding_time: "2026-09-28T10:05:00Z",
    queued_at: "2026-09-28T10:05:01Z",
    completed_at: "2026-09-28T10:05:02Z",
    findings: [],
    can_retry: false,
    failure: null,
    ...overrides,
  };
}

function page(
  versions: SubmissionVersion[],
  routes: Record<string, Handler | Handler[]>,
) {
  return mockApi({
    "GET /api/v1/me": () => json(200, me()),
    "GET /api/v1/research-works/w1": () => json(200, researchWork()),
    "GET /api/v1/research-works/w1/workflow": () =>
      json(200, workflowAt("SUPERVISOR_REVIEW")),
    "GET /api/v1/research-works/w1/submissions": () =>
      json(200, {
        prepared: true,
        items: [
          {
            id: "s1",
            research_work_id: "w1",
            requirement: { code: "DRAFT_REPORT", label: "Draft report" },
            stage: { code: "DRAFT_SUBMISSION", name: "Draft submission" },
            state: "SUBMITTED",
            submitted_at: null,
            corrections_from: null,
            is_next: false,
            can_upload: false,
            submitted_version_id: null,
            submittable_version_id: null,
            versions,
          },
        ],
        upload_policy: { max_bytes: 52428800, allowed_types: ["pdf", "docx"] },
      }),
    "GET /api/v1/submission-versions/v1/processing": () =>
      json(200, { submission_version_id: "v1", current: null, runs: [] }),
    ...routes,
  });
}

describe("Compliance evidence", () => {
  it("shows every rule's expected value, finding, location and severity as advisory evidence", async () => {
    page([version()], {
      "GET /api/v1/submission-versions/v1/compliance-reports": () =>
        json(200, {
          submission_version_id: "v1",
          items: [
            run({
              findings: [
                finding(),
                finding({
                  ordinal: 2,
                  rule_id: "minimum-references",
                  rule_type: "MIN_REFERENCE_COUNT",
                  title: "Minimum references",
                  severity: "WARNING",
                  outcome: "FAIL",
                  expected_value: { minimum: 3 },
                  actual_value: { count: 1 },
                }),
                finding({
                  ordinal: 3,
                  rule_id: "maximum-pages",
                  rule_type: "MAX_PDF_PAGE_COUNT",
                  title: "Maximum pages",
                  severity: "INFO",
                  outcome: "NOT_EVALUATED",
                  expected_value: { maximum: 60 },
                  actual_value: {
                    reason: "pagination_unavailable_for_document_type",
                  },
                  evidence: { source: "RM-032" },
                  advisory_evidence: false,
                }),
              ],
            }),
          ],
        }),
    });
    renderAt("/research-works/w1");

    const panel = await screen.findByRole("region", {
      name: "Compliance check",
    });
    expect(within(panel).getByText("Advisory")).toBeVisible();
    expect(within(panel).getByText("Checked")).toBeVisible();
    expect(
      within(panel).getByText(
        /It gives no grade and makes no academic decision/,
      ),
    ).toBeVisible();

    const [section, references, pages] = within(
      within(panel).getByRole("list", { name: "Rules checked" }),
    ).getAllByRole("listitem");
    expect(section).toHaveTextContent("Methodology section");
    expect(section).toHaveTextContent("Pass");
    expect(section).toHaveTextContent("Error");
    expect(section).toHaveTextContent("A section titled “Methodology”");
    expect(section).toHaveTextContent("Page 2, characters 0–11");
    expect(section).toHaveTextContent(
      "unverified section and reference extraction",
    );
    expect(references).toHaveTextContent("Fail");
    expect(references).toHaveTextContent("At least 3 references");
    expect(references).toHaveTextContent("1 reference");
    expect(pages).toHaveTextContent("Not evaluated");
    expect(pages).toHaveTextContent(
      "Page counts are only reliable for PDF files",
    );
    expect(pages).not.toHaveTextContent("unverified");
    expect(panel).not.toHaveTextContent(/compliant|score/i);
  });

  it("shows range checks with their limits, count and where the text was found", async () => {
    page([version()], {
      "GET /api/v1/submission-versions/v1/compliance-reports": () =>
        json(200, {
          submission_version_id: "v1",
          items: [
            run({
              findings: [
                finding({
                  rule_id: "abstract",
                  rule_type: "ABSTRACT_WORD_COUNT",
                  title: "Abstract length",
                  severity: "ERROR",
                  outcome: "FAIL",
                  expected_value: { minimum: 150, maximum: 300 },
                  actual_value: { count: 120 },
                }),
                finding({
                  ordinal: 2,
                  rule_id: "keywords",
                  rule_type: "KEYWORD_COUNT",
                  title: "Keywords",
                  severity: "WARNING",
                  outcome: "FAIL",
                  expected_value: { maximum: 2 },
                  actual_value: {
                    count: 3,
                    keywords: ["energy", "sensors", "scheduling"],
                  },
                }),
                finding({
                  ordinal: 3,
                  rule_id: "literature",
                  title: "Literature review",
                  expected_value: {
                    section_title: "Literature Review",
                    alternatives: ["Related Work"],
                  },
                }),
                finding({
                  ordinal: 4,
                  rule_id: "main-text",
                  rule_type: "MAIN_TEXT_WORD_COUNT",
                  title: "Main text",
                  severity: "ERROR",
                  outcome: "NOT_EVALUATED",
                  expected_value: { minimum: 8000 },
                  actual_value: { reason: "main_text_start_not_found" },
                  evidence: {
                    source: "RM-107",
                    validation_state: "UNVERIFIED",
                    spans: [],
                  },
                }),
              ],
            }),
          ],
        }),
    });
    renderAt("/research-works/w1");

    const panel = await screen.findByRole("region", {
      name: "Compliance check",
    });
    const [abstract, keywords, literature, main] = within(
      within(panel).getByRole("list", { name: "Rules checked" }),
    ).getAllByRole("listitem");
    expect(abstract).toHaveTextContent("From 150 to 300 words in the abstract");
    expect(abstract).toHaveTextContent("120 words in the abstract");
    expect(abstract).toHaveTextContent("Page 2, characters 0–11");
    expect(abstract).toHaveTextContent("Error");
    expect(keywords).toHaveTextContent("At most 2 keywords");
    expect(keywords).toHaveTextContent(
      "3 keywords: energy, sensors, scheduling",
    );
    expect(keywords).toHaveTextContent("Warning");
    expect(literature).toHaveTextContent(
      "A section titled “Literature Review”, or “Related Work”",
    );
    expect(main).toHaveTextContent("At least 8,000 words in the main text");
    expect(main).toHaveTextContent(
      "No introduction or first chapter was found",
    );
  });

  it("says when no standard applied instead of showing an empty pass", async () => {
    page([version()], {
      "GET /api/v1/submission-versions/v1/compliance-reports": () =>
        json(200, {
          submission_version_id: "v1",
          items: [
            run({
              status: "NO_APPLICABLE_STANDARD",
              standard_version_id: null,
            }),
          ],
        }),
    });
    renderAt("/research-works/w1");

    const panel = await screen.findByRole("region", {
      name: "Compliance check",
    });
    expect(within(panel).getByText("No standard applies")).toBeVisible();
    expect(panel).toHaveTextContent("so nothing was checked");
    expect(within(panel).queryByRole("list")).toBeNull();
  });

  it("lets a researcher check an unsubmitted version and retry a failed check", async () => {
    const failed = run({
      id: "run-9",
      run_kind: "PRE_SUBMISSION",
      status: "FAILED",
      failure: {
        code: "evaluation_unavailable",
        message: "The compliance check could not be completed.",
        retryable: true,
      },
      can_retry: true,
    });
    const calls = page([version({ submitted: false })], {
      "GET /api/v1/submission-versions/v1/compliance-reports": [
        () => json(200, { submission_version_id: "v1", items: [] }),
        () => json(200, { submission_version_id: "v1", items: [failed] }),
        () =>
          json(200, {
            submission_version_id: "v1",
            items: [
              run({
                id: "run-10",
                run_kind: "PRE_SUBMISSION",
                status: "QUEUED",
              }),
              { ...failed, can_retry: false },
            ],
          }),
      ],
      "POST /api/v1/submission-versions/v1/compliance-checks": () =>
        json(202, failed),
      "POST /api/v1/compliance-runs/run-9/retries": () =>
        json(202, run({ id: "run-10", status: "QUEUED" })),
    });
    renderAt("/research-works/w1");

    fireEvent.click(
      await screen.findByRole("button", { name: "Run pre-submission check" }),
    );
    const panel = await screen.findByRole("region", {
      name: "Pre-submission check",
    });
    expect(panel).toHaveTextContent(
      "The compliance check could not be completed.",
    );
    fireEvent.click(within(panel).getByRole("button", { name: "Retry check" }));
    expect(await screen.findByText("Queued")).toBeVisible();

    const posts = calls.filter((call) => call.key.startsWith("POST"));
    expect(posts.map((call) => call.key)).toEqual([
      "POST /api/v1/submission-versions/v1/compliance-checks",
      "POST /api/v1/compliance-runs/run-9/retries",
    ]);
    for (const post of posts) {
      expect(header(post.init, "Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
    }
  });
});
