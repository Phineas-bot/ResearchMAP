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
  MetadataCandidate,
  SubmissionMetadata,
  ValidatedValue,
  WorkMetadata,
} from "./api";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function candidate(
  overrides: Partial<MetadataCandidate> = {},
): MetadataCandidate {
  return {
    id: "c-title",
    field: "TITLE",
    outcome: "FOUND",
    confidence: "POSITIONAL",
    extracted_value: "Occupancy-aware heating schedules",
    normalized_keywords: null,
    source: {
      submission_version_id: "v2",
      version_number: 2,
      processing_run_id: "r1",
      page_number: 1,
      start_offset: 0,
      end_offset: 33,
    },
    extractor: { name: "heuristic-metadata", version: "1" },
    created_at: "2026-09-29T10:00:00Z",
    submitted: true,
    status: "PENDING",
    can_decide: true,
    decision: null,
    superseded_by: null,
    superseded_at: null,
    ...overrides,
  };
}

const validatedTitle: ValidatedValue = {
  field: "TITLE",
  revision: 1,
  value: "Heating schedules for teaching buildings",
  keywords: null,
  source_candidate_id: "c-old",
  decision_id: "d1",
  validated_by: { id: "u2", display_name: "Cora Coordinator" },
  validated_at: "2026-09-28T10:00:00Z",
};

function submission(
  overrides: Partial<SubmissionMetadata> = {},
): SubmissionMetadata {
  return {
    submission_id: "s1",
    requirement: { code: "DRAFT_REPORT", label: "Draft report" },
    validated_document_title: null,
    validated_abstract: null,
    validated_keywords: null,
    history: [],
    candidates: [],
    ...overrides,
  };
}

function metadata(overrides: Partial<WorkMetadata> = {}): WorkMetadata {
  return {
    research_work_id: "w1",
    registered_title: "Campus energy study",
    can_validate: true,
    submissions: [],
    ...overrides,
  };
}

function page(routes: Record<string, Handler | Handler[]>) {
  return mockApi({
    "GET /api/v1/me": () => json(200, me()),
    "GET /api/v1/research-works/w1": () => json(200, researchWork()),
    "GET /api/v1/research-works/w1/workflow": () =>
      json(200, workflowAt("SUPERVISOR_REVIEW")),
    ...routes,
  });
}

async function section() {
  return screen.findByRole("region", { name: "Document metadata" });
}

describe("Document metadata", () => {
  it("keeps the registered title apart from validated metadata and shows each suggestion's source", async () => {
    page({
      "GET /api/v1/research-works/w1/metadata": () =>
        json(
          200,
          metadata({
            submissions: [
              submission({
                validated_document_title: validatedTitle,
                history: [validatedTitle],
                candidates: [
                  candidate(),
                  candidate({
                    id: "c-abstract",
                    field: "ABSTRACT",
                    outcome: "NOT_FOUND",
                    confidence: "NOT_APPLICABLE",
                    extracted_value: null,
                    source: {
                      ...candidate().source,
                      page_number: null,
                      start_offset: null,
                      end_offset: null,
                    },
                  }),
                ],
              }),
            ],
          }),
        ),
    });
    renderAt("/research-works/w1");

    const found = await section();
    expect(await within(found).findByText("Registered title")).toBeVisible();
    expect(found).toHaveTextContent("Campus energy study");
    expect(found).toHaveTextContent(
      "Validated document titleHeating schedules for teaching buildings",
    );
    expect(found).toHaveTextContent("Validated by Cora Coordinator");
    const title = within(found).getByRole("region", {
      name: "Suggested document title",
    });
    expect(title).toHaveTextContent(
      "version 2 · page 1, characters 0–33 · inferred from its position",
    );
    expect(title).toHaveTextContent("Occupancy-aware heating schedules");
    expect(title).toHaveTextContent(
      "It becomes submission metadata only when someone who may validate accepts or corrects it.",
    );
    const abstract = within(found).getByRole("region", {
      name: "Suggested abstract",
    });
    expect(abstract).toHaveTextContent("Nothing was found in this version.");
    expect(abstract).toHaveTextContent("nothing found");
  });

  it("renders extracted text as text, never as markup", async () => {
    const hostile = '<img src="x" onerror="alert(1)"><b>Bold claim</b>';
    page({
      "GET /api/v1/research-works/w1/metadata": () =>
        json(
          200,
          metadata({
            submissions: [
              submission({
                candidates: [candidate({ extracted_value: hostile })],
              }),
            ],
          }),
        ),
    });
    renderAt("/research-works/w1");

    const panel = await within(await section()).findByRole("region", {
      name: "Suggested document title",
    });
    expect(panel).toHaveTextContent(hostile);
    expect(panel.querySelector("img")).toBeNull();
    expect(panel.querySelector("b")).toBeNull();
  });

  it("records a correction to the keywords with an idempotency key", async () => {
    const keywords = candidate({
      id: "c-keywords",
      field: "KEYWORDS",
      confidence: "LABELED",
      extracted_value: "energy demand; Sensor networks",
      normalized_keywords: ["energy demand", "Sensor networks"],
    });
    const calls = page({
      "GET /api/v1/research-works/w1/metadata": [
        () =>
          json(
            200,
            metadata({ submissions: [submission({ candidates: [keywords] })] }),
          ),
        () =>
          json(
            200,
            metadata({
              submissions: [
                submission({
                  candidates: [
                    { ...keywords, status: "CORRECTED", can_decide: false },
                  ],
                }),
              ],
            }),
          ),
      ],
      "POST /api/v1/metadata-candidates/c-keywords/decisions": () =>
        json(201, {
          candidate_id: "c-keywords",
          decision: {},
          validated: null,
        }),
    });
    renderAt("/research-works/w1");

    const panel = await within(await section()).findByRole("region", {
      name: "Suggested keywords",
    });
    expect(panel).toHaveTextContent(
      "As written: energy demand; Sensor networks",
    );
    fireEvent.click(within(panel).getByRole("button", { name: "Validate" }));
    fireEvent.click(within(panel).getByRole("radio", { name: "Correct" }));
    fireEvent.change(within(panel).getByLabelText("Corrected keywords"), {
      target: { value: " Energy  demand, energy demand; Heating control" },
    });
    fireEvent.click(
      within(panel).getByRole("button", { name: "Save correction" }),
    );

    expect(
      await within(await section()).findByText(
        "Decided and replaced suggestions",
      ),
    ).toBeVisible();
    const post = calls.find((call) => call.key.startsWith("POST"));
    expect(header(post?.init, "Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      decision: "CORRECT",
      corrected_value: null,
      corrected_keywords: ["Energy demand", "Heating control"],
      rationale: null,
    });
  });

  it("asks for a rationale before rejecting and never offers to accept nothing", async () => {
    const calls = page({
      "GET /api/v1/research-works/w1/metadata": () =>
        json(
          200,
          metadata({
            submissions: [
              submission({
                candidates: [
                  candidate({
                    id: "c-abstract",
                    field: "ABSTRACT",
                    outcome: "NOT_FOUND",
                    confidence: "NOT_APPLICABLE",
                    extracted_value: null,
                  }),
                ],
              }),
            ],
          }),
        ),
    });
    renderAt("/research-works/w1");

    const panel = await within(await section()).findByRole("region", {
      name: "Suggested abstract",
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Validate" }));
    expect(
      within(panel)
        .getAllByRole("radio")
        .map((option) => option.textContent),
    ).toEqual(["Correct", "Reject"]);
    fireEvent.click(within(panel).getByRole("radio", { name: "Reject" }));
    fireEvent.click(
      within(panel).getByRole("button", { name: "Reject suggestion" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Explain the rejection in at least 10 characters.",
    );
    expect(calls.some((call) => call.key.startsWith("POST"))).toBe(false);
  });

  it("shows readers suggestions and their history without controls", async () => {
    page({
      "GET /api/v1/research-works/w1/metadata": () =>
        json(
          200,
          metadata({
            can_validate: false,
            submissions: [
              submission({
                candidates: [
                  candidate({ can_decide: false }),
                  candidate({
                    id: "c-old",
                    source: { ...candidate().source, version_number: 1 },
                    status: "REJECTED",
                    can_decide: false,
                    decision: {
                      id: "d1",
                      decision: "REJECT",
                      corrected_value: null,
                      corrected_keywords: null,
                      rationale: "Taken from the cover letter.",
                      decided_by: { id: "u1", display_name: "Rui Researcher" },
                      decided_as: "researcher",
                      decided_at: "2026-09-28T10:00:00Z",
                    },
                  }),
                  candidate({
                    id: "c-older",
                    field: "ABSTRACT",
                    source: { ...candidate().source, version_number: 1 },
                    extracted_value: "An earlier abstract.",
                    status: "SUPERSEDED",
                    can_decide: false,
                    superseded_by: "c-new",
                    superseded_at: "2026-09-29T09:00:00Z",
                  }),
                ],
              }),
            ],
          }),
        ),
    });
    renderAt("/research-works/w1");

    const found = await section();
    expect(
      await within(found).findByText("Decided and replaced suggestions"),
    ).toBeVisible();
    expect(
      within(found).queryByRole("button", { name: "Validate" }),
    ).toBeNull();
    expect(found).toHaveTextContent("Rejected");
    expect(found).toHaveTextContent("“Taken from the cover letter.”");
    expect(found).toHaveTextContent("Superseded");
    expect(found).toHaveTextContent("Replaced by a newer suggestion");
    expect(found).toHaveTextContent("You can read these suggestions.");
  });
});
