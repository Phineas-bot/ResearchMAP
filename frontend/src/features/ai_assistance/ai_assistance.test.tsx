import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { header, json, me, mockApi, renderAt } from "../../test/api";
import {
  assistanceOn,
  assistanceReport,
  claim,
  cleanVersion,
  textReady,
  workWithVersions,
} from "../../test/assistance";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("AI assistance on a version", () => {
  it("states that assistance is off and asks for nothing more", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me()),
      ...workWithVersions([cleanVersion()]),
      "GET /api/v1/submission-versions/v1/processing": () =>
        json(200, textReady("v1")),
    });
    renderAt("/research-works/w1");

    expect(
      await screen.findByText(
        "AI assistance is turned off. You can still review and validate metadata by hand.",
      ),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: "Summarise" })).toBeNull();
    expect(calls.some((call) => call.key.endsWith("/ai-assistance"))).toBe(
      false,
    );
  });

  it("shows cited passages, unsupported suggestions, failures and staleness as advisory", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      ...workWithVersions([cleanVersion()]),
      "GET /api/v1/submission-versions/v1/processing": () =>
        json(200, textReady("v1")),
      "GET /api/v1/ai-assistance/status": assistanceOn,
      "GET /api/v1/submission-versions/v1/ai-assistance": () =>
        json(200, {
          state: "available",
          items: [
            assistanceReport(),
            assistanceReport({
              id: "ai-2",
              task: "METADATA",
              claims: [
                claim({
                  kind: "METADATA",
                  field: "ABSTRACT",
                  text: "Buildings on campus consume most energy.",
                  support: "UNSUPPORTED",
                  unsupported_reason: "VALUE_NOT_IN_CITED_PASSAGE",
                  evidence: [],
                }),
              ],
              stale: true,
              stale_reasons: ["MODEL_CHANGED"],
            }),
            assistanceReport({
              id: "ai-3",
              status: "UNAVAILABLE",
              unavailable_reason: "timeout",
              claims: [],
              passages: { used: 1, total: 1 },
            }),
          ],
        }),
    });
    renderAt("/research-works/w1");

    const summaries = await screen.findAllByRole("region", {
      name: "AI summary",
    });
    const summary = summaries.find((panel) =>
      panel.textContent?.includes("Ready"),
    ) as HTMLElement;
    expect(within(summary).getByText("Advisory")).toBeVisible();
    expect(within(summary).getByText("Ready")).toBeVisible();
    expect(within(summary).getByText("Cited")).toBeVisible();
    expect(summary).toHaveTextContent(
      "Occupancy-aware heating schedules for teaching buildings.",
    );
    expect(summary).toHaveTextContent("page 1, characters 0–120");
    expect(summary).toHaveTextContent(
      "It changes no record and makes no academic decision",
    );
    expect(summary).toHaveTextContent("llama-3.1-8b-instruct");
    expect(summary).toHaveTextContent("runs on institutional infrastructure");
    expect(summary).toHaveTextContent("Passages read1 of 1");

    const metadata = screen.getByRole("region", {
      name: "AI metadata suggestions",
    });
    expect(within(metadata).getByText("Unsupported")).toBeVisible();
    expect(metadata).toHaveTextContent(
      "Unsupported: not found in the cited passage.",
    );
    expect(metadata).toHaveTextContent(
      "Out of date: the AI model has changed since this ran.",
    );

    const failed = screen
      .getAllByRole("region", { name: "AI summary" })
      .find((panel) => panel.textContent?.includes("Couldn't run"));
    expect(failed).toHaveTextContent(
      "The AI model took too long to answer. You can continue without it.",
    );
    // Assistance never presents itself as a decision or a finding.
    for (const panel of [summary, metadata]) {
      expect(panel).not.toHaveTextContent(/approved|rejected|verdict|plagiar/i);
    }
    expect(
      screen.getByText(/Everyone who can read this version sees it/),
    ).toBeVisible();
  });

  it("requests assistance with a retry-safe key, and a summary of changes since the earlier version", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me()),
      ...workWithVersions([
        cleanVersion({ id: "v2", version_number: 2, submitted: false }),
        cleanVersion(),
      ]),
      "GET /api/v1/submission-versions/v1/processing": () =>
        json(200, textReady("v1")),
      "GET /api/v1/submission-versions/v2/processing": () =>
        json(200, textReady("v2")),
      "GET /api/v1/submission-versions/v2/compliance-reports": () =>
        json(200, { submission_version_id: "v2", items: [] }),
      "GET /api/v1/ai-assistance/status": assistanceOn,
      "GET /api/v1/submission-versions/v1/ai-assistance": () =>
        json(200, { state: "available", items: [] }),
      "GET /api/v1/submission-versions/v2/ai-assistance": [
        () => json(200, { state: "available", items: [] }),
        () =>
          json(200, {
            state: "available",
            items: [
              assistanceReport({
                id: "ai-9",
                task: "VERSION_CHANGES",
                status: "QUEUED",
                version_number: 2,
                compared_version_number: 1,
                completed_at: null,
                claims: [],
                provenance: null,
                passages: null,
                limitations: [],
              }),
            ],
          }),
      ],
      "POST /api/v1/submission-versions/v2/ai-assistance": () =>
        json(202, assistanceReport({ id: "ai-9", status: "QUEUED" })),
    });
    renderAt("/research-works/w1");

    const actions = await screen.findByRole("group", {
      name: "AI assistance for version 2",
    });
    fireEvent.click(
      within(actions).getByRole("button", {
        name: "Summarise changes since v1",
      }),
    );

    const queued = await screen.findByRole("region", {
      name: "AI summary of changes",
    });
    expect(within(queued).getByText("Queued")).toBeVisible();
    expect(queued).toHaveTextContent("This updates automatically.");
    const post = calls.find(
      (call) =>
        call.key === "POST /api/v1/submission-versions/v2/ai-assistance",
    );
    expect(header(post?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(header(post?.init, "Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      task: "VERSION_CHANGES",
      compared_version_id: "v1",
    });
    // The earliest version has nothing older to compare with.
    const first = screen.getByRole("group", {
      name: "AI assistance for version 1",
    });
    expect(
      within(first).queryByRole("button", { name: /changes since/ }),
    ).toBeNull();
  });

  it("waits for the version's text before offering assistance", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      ...workWithVersions([cleanVersion()]),
      "GET /api/v1/submission-versions/v1/processing": () =>
        json(200, { submission_version_id: "v1", current: null, runs: [] }),
      "GET /api/v1/ai-assistance/status": assistanceOn,
    });
    renderAt("/research-works/w1");

    expect(
      await screen.findByText(
        "AI assistance becomes available once this version's text is ready.",
      ),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: "Summarise" })).toBeNull();
  });
});

describe("AI suggestions in metadata validation", () => {
  it("copies a cited suggestion into the RM-033 correction, which the person still saves", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me()),
      ...workWithVersions([]),
      "GET /api/v1/research-works/w1/metadata": () =>
        json(200, {
          research_work_id: "w1",
          registered_title: "Campus energy study",
          can_validate: true,
          submissions: [
            {
              submission_id: "s1",
              requirement: { code: "DRAFT_REPORT", label: "Draft report" },
              validated_document_title: null,
              validated_abstract: null,
              validated_keywords: null,
              history: [],
              candidates: [
                {
                  id: "c-title",
                  field: "TITLE",
                  outcome: "FOUND",
                  confidence: "POSITIONAL",
                  extracted_value: "Rui Researcher",
                  normalized_keywords: null,
                  source: {
                    submission_version_id: "v1",
                    version_number: 1,
                    processing_run_id: "r1",
                    page_number: 1,
                    start_offset: 35,
                    end_offset: 49,
                  },
                  extractor: { name: "heuristic-metadata", version: "1" },
                  created_at: "2026-09-29T10:00:00Z",
                  submitted: true,
                  status: "PENDING",
                  can_decide: true,
                  decision: null,
                  superseded_by: null,
                  superseded_at: null,
                },
              ],
            },
          ],
        }),
      "GET /api/v1/ai-assistance/status": assistanceOn,
      "GET /api/v1/submission-versions/v1/ai-assistance": () =>
        json(200, {
          state: "available",
          items: [
            assistanceReport({
              id: "ai-meta",
              task: "METADATA",
              claims: [
                claim({
                  kind: "METADATA",
                  field: "TITLE",
                  text: "Occupancy-aware heating schedules",
                }),
              ],
            }),
          ],
        }),
      "POST /api/v1/metadata-candidates/c-title/decisions": () => json(201, {}),
    });
    renderAt("/research-works/w1");

    const panel = await screen.findByRole("region", {
      name: "Suggested document title",
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Validate" }));
    fireEvent.click(
      await within(panel).findByRole("button", { name: "Use AI suggestion" }),
    );

    expect(
      within(panel).getByLabelText("Corrected document title"),
    ).toHaveValue("Occupancy-aware heating schedules");
    expect(within(panel).getByLabelText("Note (optional)")).toHaveValue(
      "Corrected using AI assistance report ai-meta.",
    );
    // Nothing is recorded until the person saves their decision.
    expect(calls.some((call) => call.key.startsWith("POST"))).toBe(false);

    fireEvent.click(
      within(panel).getByRole("button", { name: "Save correction" }),
    );
    await vi.waitFor(() =>
      expect(calls.some((call) => call.key.startsWith("POST"))).toBe(true),
    );
    const post = calls.find((call) => call.key.startsWith("POST"));
    expect(JSON.parse(String(post?.init?.body))).toMatchObject({
      decision: "CORRECT",
      corrected_value: "Occupancy-aware heating schedules",
    });
  });

  function abstractPage(items: ReturnType<typeof assistanceReport>[]) {
    return mockApi({
      "GET /api/v1/me": () => json(200, me()),
      ...workWithVersions([]),
      "GET /api/v1/research-works/w1/metadata": () =>
        json(200, {
          research_work_id: "w1",
          registered_title: "Campus energy study",
          can_validate: true,
          submissions: [
            {
              submission_id: "s1",
              requirement: { code: "DRAFT_REPORT", label: "Draft report" },
              validated_document_title: null,
              validated_abstract: null,
              validated_keywords: null,
              history: [],
              candidates: [
                {
                  id: "c-abstract",
                  field: "ABSTRACT",
                  outcome: "FOUND",
                  confidence: "LABELED",
                  extracted_value: "Campus buildings use most of the energy.",
                  normalized_keywords: null,
                  source: {
                    submission_version_id: "v1",
                    version_number: 1,
                    processing_run_id: "r1",
                    page_number: 1,
                    start_offset: 60,
                    end_offset: 100,
                  },
                  extractor: { name: "heuristic-metadata", version: "1" },
                  created_at: "2026-09-29T10:00:00Z",
                  submitted: true,
                  status: "PENDING",
                  can_decide: true,
                  decision: null,
                  superseded_by: null,
                  superseded_at: null,
                },
              ],
            },
          ],
        }),
      "GET /api/v1/ai-assistance/status": assistanceOn,
      "GET /api/v1/submission-versions/v1/ai-assistance": () =>
        json(200, { state: "available", items }),
    });
  }

  const unsupportedAbstract = assistanceReport({
    id: "ai-new",
    task: "METADATA",
    claims: [
      claim({
        kind: "METADATA",
        field: "ABSTRACT",
        text: "Buildings on campus consume most energy.",
        support: "UNSUPPORTED",
        unsupported_reason: "VALUE_NOT_IN_CITED_PASSAGE",
        evidence: [],
      }),
    ],
  });

  async function openDecision() {
    const panel = await screen.findByRole("region", {
      name: "Suggested abstract",
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Validate" }));
    await within(panel).findByRole("button", { name: "Accept suggestion" });
    return panel;
  }

  it("never offers an unsupported or out-of-date suggestion for copying", async () => {
    abstractPage([
      unsupportedAbstract,
      assistanceReport({
        id: "ai-stale",
        task: "METADATA",
        stale: true,
        stale_reasons: ["MODEL_CHANGED"],
        claims: [
          claim({
            kind: "METADATA",
            field: "ABSTRACT",
            text: "Campus buildings use most of the energy.",
          }),
        ],
      }),
    ]);
    renderAt("/research-works/w1");

    const panel = await openDecision();
    expect(
      within(panel).queryByRole("button", { name: "Use AI suggestion" }),
    ).toBeNull();
  });

  it("offers the newest cited suggestion even when a newer report has none", async () => {
    abstractPage([
      unsupportedAbstract,
      assistanceReport({
        id: "ai-old",
        task: "METADATA",
        claims: [
          claim({
            kind: "METADATA",
            field: "ABSTRACT",
            text: "Campus buildings use most of the energy.",
          }),
        ],
      }),
    ]);
    renderAt("/research-works/w1");

    const panel = await openDecision();
    fireEvent.click(
      await within(panel).findByRole("button", { name: "Use AI suggestion" }),
    );
    expect(within(panel).getByLabelText("Corrected abstract")).toHaveValue(
      "Campus buildings use most of the energy.",
    );
    expect(within(panel).getByLabelText("Note (optional)")).toHaveValue(
      "Corrected using AI assistance report ai-old.",
    );
  });
});

describe("AI explanation of related work", () => {
  const work = {
    research_work_id: "w1",
    submission_version_id: "v1",
    title: "Low-power campus sensor network",
    abstract: "Sensors measure campus energy demand.",
    keywords: ["energy"],
    research_type: "BSC_PROJECT",
    status: "active",
    department_id: "cs",
    department_name: "Computer Science",
    submitted_at: "2026-09-30T10:00:00Z",
    score: 0.82,
    keyword_score: 0.61,
    semantic_similarity: 0.9,
    matched_fields: ["title"],
    snippet: "Sensors measure campus energy demand.",
    research_work_url: "/research-works/w1",
  };
  const explanation = assistanceReport({
    id: "ai-rel",
    task: "RELATED_WORK",
    related_work: { id: "w3", title: "Advisory energy comparison" },
    claims: [
      claim({
        kind: "EXPLANATION",
        text: "Both use occupancy sensors to reduce building energy.",
      }),
    ],
  });

  it("asks privately for an explanation of a related work and shows it as advisory", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/research-search": () =>
        json(200, {
          query: "campus energy",
          mode: "HYBRID",
          index_state: "READY",
          degraded_reason: null,
          configuration_version: "hybrid-research-search-v1",
          model: {
            name: "researchmap/hashing-embedder",
            revision: "1",
            weights_sha256: "0".repeat(64),
            dimensions: 384,
            preprocessing_version: "research-search-v1",
          },
          visibility: "AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY",
          total: 1,
          research_type_facets: [],
          department_facets: [],
          items: [work],
          next_cursor: null,
        }),
      "GET /api/v1/research-works/w1/related": () =>
        json(200, {
          root_work_id: "w1",
          visibility: "AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY",
          total: 1,
          items: [
            {
              ...work,
              research_work_id: "w3",
              title: "Advisory energy comparison",
              research_work_url: "/research-works/w3",
              relationship: {
                relationship_type: "RELATED_TO",
                source_id: "w1",
                target_id: "w3",
                basis: "SEMANTIC_SIMILARITY",
                kind: "ADVISORY",
                confidence: 0.8,
                provenance: {
                  source_type: "RM050_SEARCH_PROJECTION",
                  source_record_id: "v3",
                  validation_state: "UNVERIFIED",
                  validated_at: null,
                  projection_version: "rm-052-v1",
                  configuration_version: "hybrid-research-search-v1",
                  index_version_id: "i1",
                },
              },
            },
          ],
        }),
      "GET /api/v1/research-works/w1/lineage": () =>
        json(200, {
          root_work_id: "w1",
          visibility: "AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY",
          total: 0,
          nodes: [work],
          edges: [],
          areas: [],
        }),
      "GET /api/v1/ai-assistance/status": assistanceOn,
      "GET /api/v1/research-works/w1/ai-assistance/related-work": [
        () => json(200, { state: "available", items: [] }),
        () => json(200, { state: "available", items: [explanation] }),
      ],
      "POST /api/v1/research-works/w1/ai-assistance/related-work": () =>
        json(202, explanation),
    });
    renderAt("/discover?q=campus%20energy");
    fireEvent.click(
      await screen.findByRole("button", { name: "Explore relationships" }),
    );

    expect(
      await screen.findByText("Optional AI assistance, visible only to you."),
    ).toBeVisible();
    const explain = screen.getByRole("button", {
      name: "Explain relationship with Advisory energy comparison",
    });
    // It waits until earlier explanations have loaded, so none is requested twice.
    await vi.waitFor(() => expect(explain).toBeEnabled());
    fireEvent.click(explain);

    const panel = await screen.findByRole("region", {
      name: "AI explanation of the relationship",
    });
    expect(panel).toHaveTextContent(
      "Both use occupancy sensors to reduce building energy.",
    );
    expect(within(panel).getByText("Advisory")).toBeVisible();
    const post = calls.find((call) => call.key.startsWith("POST"));
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      related_work_id: "w3",
    });
    expect(header(post?.init, "X-CSRF-Token")).toBe("csrf-123");
  });
});
