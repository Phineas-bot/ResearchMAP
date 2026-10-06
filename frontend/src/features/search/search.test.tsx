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

  it("names the missing model, not the index, when the model can't load", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/research-search": () =>
        json(200, {
          ...searchPage,
          mode: "KEYWORD_ONLY",
          index_state: "READY",
          degraded_reason: "model_unavailable",
          model: null,
        }),
    });

    renderAt("/discover?q=campus%20energy");

    const notice = (
      await screen.findByText("Search by meaning is unavailable")
    ).closest("[role=status]") as HTMLElement;
    expect(notice).toHaveTextContent("The search model couldn't be loaded");
    expect(notice).not.toHaveTextContent(/index/i);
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
      await screen.findByText("Search by meaning is limited for now"),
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

  it("opens keyboard-usable lineage and its equivalent structured list", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/research-search": () => json(200, searchPage),
      "GET /api/v1/research-works/w1/related": () =>
        json(200, {
          root_work_id: "w1",
          visibility: "AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY",
          total: 1,
          items: [
            {
              ...searchPage.items[0],
              research_work_id: "w3",
              title: "Advisory energy comparison",
              research_work_url: "/research-works/w3",
              snippet: "A permitted abstract preview.",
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
          total: 1,
          nodes: [
            searchPage.items[0],
            {
              ...searchPage.items[0],
              research_work_id: "w2",
              title: "Earlier verified sensor study",
              research_work_url: "/research-works/w2",
            },
          ],
          edges: [
            {
              relationship_type: "EXTENDS",
              source_id: "w1",
              target_id: "w2",
              basis: "DECLARED_CONTINUATION",
              kind: "RECORDED",
              confidence: null,
              provenance: {
                source_type: "MANUAL_VALIDATION",
                source_record_id: "r1",
                validation_state: "VERIFIED",
                validated_at: "2026-10-01T10:00:00Z",
                projection_version: "rm-052-v1",
                configuration_version: null,
                index_version_id: null,
              },
            },
          ],
          areas: [
            {
              research_area_id: "a1",
              code: "ENERGY",
              name: "Sustainable energy",
              graph_url: "/graph/research-areas/a1",
            },
          ],
        }),
      "GET /api/v1/graph/research-areas/a1": () =>
        json(200, {
          area: {
            research_area_id: "a1",
            code: "ENERGY",
            name: "Sustainable energy",
            graph_url: "/graph/research-areas/a1",
          },
          visibility: "AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY",
          total: 1,
          nodes: [searchPage.items[0]],
          edges: [],
        }),
    });

    renderAt("/discover?q=campus%20energy");
    fireEvent.click(
      await screen.findByRole("button", { name: "Explore relationships" }),
    );

    expect(
      await screen.findByRole("heading", { name: "Lineage" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Earlier verified sensor study" }),
    ).toHaveAttribute("href", "/research-works/w2");
    expect(screen.getByText("Recorded")).toBeInTheDocument();
    expect(screen.getByText("Suggested")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Sustainable energy" }));
    expect(
      await screen.findByRole("list", { name: "Research area works" }),
    ).toBeInTheDocument();
  });
});
