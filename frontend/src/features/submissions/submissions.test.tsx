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
import type {
  OutputList,
  ProcessingRun,
  ProcessingSummary,
  ResearchOutput,
  Submission,
  SubmissionList,
  SubmissionVersion,
} from "./api";

const researcher = () => json(200, me());
const POLICY: SubmissionList["upload_policy"] = {
  max_bytes: 50 * 1024 * 1024,
  // New uploads are PDF only (RM-103).
  allowed_types: ["pdf"],
};
const SHA = "3f9a1c2e".padEnd(56, "0") + "7d41b09e";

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
    can_upload: false,
    submitted_version_id: null,
    submittable_version_id: null,
    versions: [],
    ...overrides,
  };
}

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
    sha256: SHA,
    uploaded_by: { id: "u1", display_name: "Rui Researcher" },
    uploaded_at: "2026-09-28T10:00:00Z",
    scan_status: "CLEAN",
    scan_unavailable: false,
    submitted: false,
    can_download: true,
    ...overrides,
  };
}

function listOf(...items: Submission[]): SubmissionList {
  return { prepared: true, items, upload_policy: POLICY };
}

function processing(overrides: Partial<ProcessingRun> = {}): ProcessingSummary {
  const run: ProcessingRun = {
    id: "run-1",
    submission_version_id: "v1",
    retry_of_run_id: null,
    status: "COMPLETE",
    warnings: [],
    failure: null,
    artifacts: {
      text_sha256: SHA,
      page_count: 4,
      character_count: 1200,
      section_count: 3,
      reference_count: 2,
      chunk_count: 4,
      active_for_retrieval: true,
    },
    queued_at: "2026-09-28T10:01:00Z",
    started_at: "2026-09-28T10:01:01Z",
    completed_at: "2026-09-28T10:01:02Z",
    can_retry: false,
    ...overrides,
  };
  return { submission_version_id: "v1", current: run, runs: [run] };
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
        json(
          200,
          listOf(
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
          ),
        ),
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

  it("names the submitted version, and says when work submitted before files has none", async () => {
    page({
      "GET /api/v1/research-works/w1/submissions": () =>
        json(
          200,
          listOf(
            submission({
              state: "SUBMITTED",
              submitted_at: "2026-09-27T10:00:00Z",
              submitted_version_id: "v2",
              versions: [
                version({ id: "v2", version_number: 2, submitted: true }),
                version(),
              ],
            }),
            submission({
              id: "s2",
              requirement: { code: "FINAL_REPORT", label: "Final report" },
              state: "SUBMITTED",
              submitted_at: "2026-09-27T10:00:00Z",
            }),
          ),
        ),
    });
    renderAt("/research-works/w1");

    const list = await screen.findByRole("list", {
      name: "Required submissions",
    });
    const [draft, final] = within(list).getAllByRole("listitem", {
      name: (_, element) => element.classList.contains("deliverables__item"),
    });
    expect(draft).toHaveTextContent("Submitted — version 2");
    expect(final).toHaveTextContent("Submitted — no file attached");
  });

  it("shows each version's scan state and links only clean versions for download", async () => {
    page({
      "GET /api/v1/research-works/w1/submissions": () =>
        json(
          200,
          listOf(
            submission({
              state: "MISSING",
              is_next: true,
              can_upload: true,
              versions: [
                version({
                  id: "v4",
                  version_number: 4,
                  scan_status: "PENDING_SCAN",
                  can_download: false,
                }),
                version({
                  id: "v3",
                  version_number: 3,
                  scan_status: "PENDING_SCAN",
                  scan_unavailable: true,
                  can_download: false,
                }),
                version({
                  id: "v2",
                  version_number: 2,
                  scan_status: "INFECTED",
                  can_download: false,
                }),
                version(),
              ],
            }),
          ),
        ),
    });
    renderAt("/research-works/w1");

    const versions = await screen.findByRole("list", {
      name: "Versions of the draft report",
    });
    const [scanning, unavailable, rejected, ready] =
      within(versions).getAllByRole("listitem");
    expect(scanning).toHaveTextContent("Version 4.");
    expect(scanning).toHaveTextContent("Scanning");
    expect(unavailable).toHaveTextContent("Scan unavailable");
    expect(unavailable).toHaveTextContent("retried automatically");
    expect(rejected).toHaveTextContent("Rejected");
    expect(rejected).toHaveTextContent("found a threat");
    expect(ready).toHaveTextContent("Ready");
    expect(ready).toHaveTextContent("1.2 MB");
    expect(ready).toHaveTextContent("SHA-256 3f9a1c2e…7d41b09e");
    expect(within(ready).getByText("3f9a1c2e…7d41b09e")).toHaveAttribute(
      "title",
      SHA,
    );
    // A clean PDF opens in the browser (RM-103) and can be downloaded.
    const links = within(versions).getAllByRole("link");
    expect(links).toHaveLength(2);
    expect(links[0]).toHaveAccessibleName(
      "View version 1 (opens in a new tab)",
    );
    expect(links[0]).toHaveAttribute(
      "href",
      "/api/v1/submission-versions/v1/view",
    );
    expect(links[0]).toHaveAttribute("target", "_blank");
    expect(links[0]).toHaveAttribute("rel", "noopener noreferrer");
    expect(links[1]).toHaveAccessibleName("Download version 1");
    expect(links[1]).toHaveAttribute(
      "href",
      "/api/v1/submission-versions/v1/file",
    );
  });

  it("shows traceable processing state and queues an allowed retry", async () => {
    const partial = processing({
      status: "PARTIAL",
      warnings: ["layout_incomplete"],
      artifacts: {
        text_sha256: SHA,
        page_count: 4,
        character_count: 1200,
        section_count: 3,
        reference_count: 2,
        chunk_count: 4,
        active_for_retrieval: false,
      },
      can_retry: true,
    });
    const retrying = processing({
      id: "run-2",
      retry_of_run_id: "run-1",
      status: "RETRYING",
      started_at: null,
      completed_at: null,
      artifacts: {
        text_sha256: null,
        page_count: null,
        character_count: null,
        section_count: null,
        reference_count: null,
        chunk_count: null,
        active_for_retrieval: false,
      },
    });
    const calls = page({
      "GET /api/v1/research-works/w1/submissions": () =>
        json(200, listOf(submission({ versions: [version()] }))),
      "GET /api/v1/submission-versions/v1/processing": [
        () => json(200, partial),
        () => json(200, retrying),
      ],
      "POST /api/v1/processing-runs/run-1/retries": () =>
        json(201, retrying.current),
    });
    renderAt("/research-works/w1");

    expect(await screen.findByText("Partially processed")).toBeVisible();
    expect(screen.getByText(/not used for search or analysis/)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Retry processing" }));
    expect(await screen.findByText("Retrying processing")).toBeVisible();
    const post = calls.find((call) => call.key.startsWith("POST"));
    expect(header(post?.init, "Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("uploads a file as the next version with an idempotency key", async () => {
    const scanning = version({
      id: "v1",
      scan_status: "PENDING_SCAN",
      can_download: false,
    });
    const calls = page({
      "GET /api/v1/research-works/w1/submissions": [
        () =>
          json(200, listOf(submission({ state: "MISSING", can_upload: true }))),
        () =>
          json(
            200,
            listOf(
              submission({
                state: "MISSING",
                can_upload: true,
                versions: [scanning],
              }),
            ),
          ),
      ],
      "POST /api/v1/submissions/s1/versions": () => json(201, scanning),
    });
    renderAt("/research-works/w1");

    const section = await screen.findByRole("region", { name: "Deliverables" });
    fireEvent.click(
      await within(section).findByRole("button", { name: "Upload file" }),
    );
    const input = within(section).getByLabelText("File");
    expect(input).toHaveAccessibleDescription(
      "PDF, up to 50 MB. Each upload becomes a new version; earlier versions stay unchanged.",
    );
    const file = new File(["%PDF-1.7"], "Draft report.pdf", {
      type: "application/pdf",
    });
    fireEvent.change(input, { target: { files: [file] } });
    fireEvent.click(
      within(section).getByRole("button", { name: "Upload version" }),
    );

    expect(
      await within(section).findByRole("list", {
        name: "Versions of the draft report",
      }),
    ).toHaveTextContent("Scanning");
    const post = calls.find((call) => call.key.startsWith("POST"));
    expect(header(post?.init, "Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
    const body = post?.init?.body;
    expect(body).toBeInstanceOf(FormData);
    expect(((body as FormData).get("file") as File).name).toBe(
      "Draft report.pdf",
    );
  });

  it("shows a scanned version as Ready without a reload", async () => {
    page({
      "GET /api/v1/research-works/w1/submissions": [
        () =>
          json(
            200,
            listOf(
              submission({
                state: "MISSING",
                can_upload: true,
                versions: [
                  version({ scan_status: "PENDING_SCAN", can_download: false }),
                ],
              }),
            ),
          ),
        () =>
          json(
            200,
            listOf(
              submission({
                state: "READY",
                can_upload: true,
                submittable_version_id: "v1",
                versions: [version()],
              }),
            ),
          ),
      ],
    });
    renderAt("/research-works/w1");

    const versions = await screen.findByRole("list", {
      name: "Versions of the draft report",
    });
    expect(versions).toHaveTextContent("Scanning");
    expect(
      await within(versions).findByRole(
        "link",
        { name: "Download version 1" },
        { timeout: 8000 },
      ),
    ).toBeVisible();
  }, 10000);

  it("offers only a download for a Word version from before PDF-only uploads", async () => {
    page({
      "GET /api/v1/research-works/w1/submissions": () =>
        json(
          200,
          listOf(
            submission({
              versions: [
                version({
                  original_filename: "Draft report.docx",
                  media_type:
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                }),
              ],
            }),
          ),
        ),
    });
    renderAt("/research-works/w1");

    const section = await screen.findByRole("region", { name: "Deliverables" });
    const versions = await within(section).findByRole("list", {
      name: "Versions of the draft report",
    });
    expect(
      within(versions)
        .getAllByRole("link")
        .map((link) => link.getAttribute("aria-label")),
    ).toEqual(["Download version 1"]);
  });

  it("checks the file type and size before sending anything", async () => {
    const calls = page({
      "GET /api/v1/research-works/w1/submissions": () =>
        json(200, listOf(submission({ state: "MISSING", can_upload: true }))),
    });
    renderAt("/research-works/w1");

    const section = await screen.findByRole("region", { name: "Deliverables" });
    fireEvent.click(
      await within(section).findByRole("button", { name: "Upload file" }),
    );
    const input = within(section).getByLabelText("File");
    const upload = within(section).getByRole("button", {
      name: "Upload version",
    });

    fireEvent.click(upload);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Choose a file to upload.",
    );
    fireEvent.change(input, {
      target: { files: [new File(["notes"], "notes.txt")] },
    });
    fireEvent.click(upload);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Choose a PDF file.",
    );
    fireEvent.change(input, {
      target: { files: [new File(["PK"], "Thesis.docx")] },
    });
    fireEvent.click(upload);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Word documents are no longer accepted. Save your document as a PDF",
    );
    const big = new File(["x"], "big.pdf");
    Object.defineProperty(big, "size", { value: 60 * 1024 * 1024 });
    fireEvent.change(input, { target: { files: [big] } });
    fireEvent.click(upload);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This file is larger than 50 MB.",
    );
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(calls.some((call) => call.key.startsWith("POST"))).toBe(false);
  });

  it("shows staff the requirement status without upload controls", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": () =>
        json(200, researchWork({ audience: "department_coordinator" })),
      "GET /api/v1/research-works/w1/workflow": () =>
        json(200, workflowAt("DRAFT_SUBMISSION")),
      "GET /api/v1/research-works/w1/submissions": () =>
        json(200, listOf(submission({ state: "READY", is_next: true }))),
    });
    renderAt("/research-works/w1");

    const section = await screen.findByRole("region", { name: "Deliverables" });
    expect(await within(section).findByText("Ready to submit")).toBeVisible();
    expect(within(section).queryByRole("button")).toBeNull();
    expect(section).toHaveTextContent(
      "You see a version once it has been submitted.",
    );
  });

  it("says requirements are being prepared until the worker has created them", async () => {
    page({
      "GET /api/v1/research-works/w1/submissions": () =>
        json(200, { prepared: false, items: [], upload_policy: POLICY }),
    });
    renderAt("/research-works/w1");

    expect(
      await screen.findByText("Requirements are being prepared."),
    ).toBeVisible();
  });
});

describe("Outputs", () => {
  it("offers publication only to a participant on completed work", async () => {
    page({
      "GET /api/v1/research-works/w1": () =>
        json(200, researchWork({ status: "completed", audience: "owner" })),
      "GET /api/v1/research-works/w1/outputs": () =>
        json(200, {
          items: [dataset],
          allowed_types: allowed,
          can_create: false,
        }),
    });
    renderAt("/research-works/w1");

    const section = await screen.findByRole("region", { name: "Outputs" });
    expect(
      await within(section).findByRole("link", { name: "Request publication" }),
    ).toHaveAttribute("href", "/research-outputs/o1/publication-request");
  });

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
    expect(
      within(section).queryByRole("link", { name: "Request publication" }),
    ).toBeNull();
    expect(section).toHaveTextContent(
      "Publishing one needs a separate approval.",
    );
  });
});
