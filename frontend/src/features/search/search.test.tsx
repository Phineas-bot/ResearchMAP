import {
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { json, me, mockApi, renderAt } from "../../test/api";

const searchPage = {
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
  research_type_facets: [
    { value: "BSC_PROJECT", label: "BSc project", count: 1 },
  ],
  department_facets: [{ value: "cs", label: "Computer Science", count: 1 }],
  items: [
    {
      research_work_id: "w1",
      submission_version_id: "v1",
      title: "Low-power campus sensor network",
      abstract: "Sensors measure campus energy demand.",
      keywords: ["energy", "sensors"],
      research_type: "BSC_PROJECT",
      status: "active",
      department_id: "cs",
      department_name: "Computer Science",
      submitted_at: "2026-09-30T10:00:00Z",
      score: 0.82,
      keyword_score: 0.61,
      semantic_similarity: 0.9,
      matched_fields: ["title", "abstract"],
      snippet: "Sensors measure campus energy demand.",
      research_work_url: "/research-works/w1",
    },
  ],
  next_cursor: null,
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("authorized research discovery", () => {
  it("shows relevance, authorized facets and the explicit visibility boundary", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/research-search": () => json(200, searchPage),
    });

    renderAt("/discover?q=campus%20energy");

    expect(
      await screen.findByRole("link", {
        name: "Low-power campus sensor network",
      }),
    ).toHaveAttribute("href", "/research-works/w1");
    expect(
      screen.getByText(/counts, filters and previews/),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Keyword and semantic relevance"),
    ).toBeInTheDocument();
    expect(screen.getByText("title")).toBeInTheDocument();
    expect(screen.getByText("abstract")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("checkbox", { name: /Computer Science/ }));
    await screen.findByRole("link", {
      name: "Low-power campus sensor network",
    });
    const latest = calls.filter(
      (call) => call.key === "GET /api/v1/research-search",
    );
    expect(latest.length).toBeGreaterThan(1);
  });

  it("labels keyword-only fallback and submits the global search", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/research-search": () =>
        json(200, {
          ...searchPage,
          mode: "KEYWORD_ONLY",
          index_state: "STALE",
          degraded_reason: "visible_index_incomplete",
        }),
    });

    renderAt("/discover?q=campus%20energy");

    expect(
      await screen.findByText("Semantic search is temporarily limited"),
    ).toBeInTheDocument();
    expect(screen.getByText("Keyword relevance")).toBeInTheDocument();

    const header = screen.getByRole("banner");
    fireEvent.change(
      within(header).getByRole("searchbox", {
        name: "Search institutional research",
      }),
      { target: { value: "privacy sensors" } },
    );
    fireEvent.submit(within(header).getByRole("search"));
    await waitFor(() =>
      expect(screen.getByLabelText("Search research")).toHaveValue(
        "privacy sensors",
      ),
    );
  });
});
