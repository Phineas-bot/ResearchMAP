import {
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { header, json, me, mockApi, renderAt } from "../../test/api";
import { latest } from "../../test/evidence";
import { literature, search } from "../../test/literature";
import type { ProposalDetail } from "../proposals/api";

const detail: ProposalDetail = {
  id: "p1",
  title: "Low-cost sensor networks for campus energy demand",
  research_type: "MASTERS_THESIS",
  status: "draft",
  department: { id: "cs", code: "CS", name: "Computer Science" },
  owner: { id: "u1", display_name: "Rui Researcher" },
  current_version_number: 2,
  created_at: "2026-09-20T10:00:00Z",
  updated_at: "2026-09-21T10:00:00Z",
  submitted_at: null,
  submitted_version_number: null,
  decided_at: null,
  semester: null,
  research_work: null,
  current_revision: {
    id: "v2",
    proposal_id: "p1",
    version_number: 2,
    title: "Low-cost sensor networks for campus energy demand",
    abstract: "Campus buildings use most of the university's energy.",
    keywords: ["energy demand", "sensor networks"],
    methodology_summary: "Six-week deployment of 40 sensor nodes.",
    created_by: "u1",
    created_at: "2026-09-21T10:00:00Z",
  },
  revisions: [
    {
      id: "v1",
      version_number: 1,
      title: "Low-cost sensor networks for campus energy demand",
      created_at: "2026-09-20T10:00:00Z",
    },
    {
      id: "v2",
      version_number: 2,
      title: "Low-cost sensor networks for campus energy demand",
      created_at: "2026-09-21T10:00:00Z",
    },
  ],
};

const owner = {
  "GET /api/v1/me": () => json(200, me()),
  "GET /api/v1/proposals/p1": () => json(200, detail),
  "GET /api/v1/proposal-analyses": latest("p1", null),
};

async function evidence() {
  renderAt("/proposals/p1");
  fireEvent.mouseDown(await screen.findByRole("tab", { name: /Evidence/ }));
  return screen.findByRole("region", { name: "Published literature" });
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("published literature (RM-115)", () => {
  it("says what leaves before searching, and searches the current revision", async () => {
    const calls = mockApi({
      ...owner,
      "GET /api/v1/proposals/p1/literature": literature(null),
      "POST /api/v1/proposal-versions/v2/literature-searches": () =>
        json(202, {
          enabled: true,
          reference_version_number: 2,
          search: search({
            status: "queued",
            completed_at: null,
            total_results: null,
            works: [],
          }),
        }),
    });
    const panel = await evidence();

    expect(panel).toHaveTextContent(
      "Find papers already published on this topic, from OpenAlex.",
    );
    expect(panel).toHaveTextContent(
      "Sends this revision's title and keywords to OpenAlex. Nothing else leaves ResearchMAP.",
    );
    expect(panel).toHaveTextContent("Not run yet");
    fireEvent.click(
      within(panel).getByRole("button", { name: "Find published literature" }),
    );

    const searching = await screen.findByText("Searching OpenAlex…");
    const region = searching.closest("section") as HTMLElement;
    expect(region).toHaveTextContent(
      "External · OpenAlex" +
        "Searched for Low-cost sensor networks for campus energy demand with keywords energy demand, sensor networks",
    );
    const post = calls.find(
      (call) =>
        call.key === "POST /api/v1/proposal-versions/v2/literature-searches",
    );
    expect(header(post?.init, "X-CSRF-Token")).toBe("csrf-123");
  });

  it("lists published works with where they came from", async () => {
    mockApi({
      ...owner,
      "GET /api/v1/proposals/p1/literature": literature(search()),
    });
    const panel = await evidence();

    expect(panel).toHaveTextContent(/Ran on r2/);
    expect(panel).toHaveTextContent("External · OpenAlex");
    const list = within(panel).getByRole("list", {
      name: "Published works from OpenAlex",
    });
    const [first, second] = within(list).getAllByRole("listitem");
    const link = within(first).getByRole("link", {
      name: "Mobile money fraud detection using data analysis and visualization techniques, opens in a new tab",
    });
    expect(link).toHaveAttribute(
      "href",
      "https://doi.org/10.1007/s11042-023-16068-4",
    );
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(first).toHaveTextContent(
      "Rizik M. H. Al-Sayyed, Esraa Alhenawi, Hadeel Alazzam, et al.",
    );
    expect(first).toHaveTextContent(
      "2023Multimedia Tools and Applications63 citations",
    );
    expect(
      within(first).queryByRole("link", { name: /Open access/ }),
    ).toBeNull();
    // No DOI: the title links to the work's OpenAlex page.
    expect(within(second).getAllByRole("link")[0]).toHaveAttribute(
      "href",
      "https://openalex.org/W3016757214",
    );
    expect(second).toHaveTextContent(
      "Tahereh Pourhabibi, Kok-Leong Ong, Booi Kam",
    );
    expect(second).not.toHaveTextContent("et al.");
    expect(second).toHaveTextContent("1,451 citations");
    expect(
      within(second).getByRole("link", {
        name: "Open access, opens in a new tab",
      }),
    ).toHaveAttribute(
      "href",
      "https://www.sciencedirect.com/science/article/pii/S0167923620300580/pdf",
    );
    expect(panel).toHaveTextContent(
      "These are not ResearchMAP records. They inform your literature review and never approve or reject a proposal.",
    );
    expect(within(panel).queryByRole("button")).toBeNull();

    const about = screen.getByRole("region", { name: "About this search" });
    expect(about).toHaveTextContent("OpenAlex openalex-works-v1");
    expect(about).toHaveTextContent(
      "This revision's title and keywords, nothing else",
    );
    expect(about).toHaveTextContent("The 2 most relevant of 6,734 matches");
    expect(about).toHaveTextContent(/within 7 days/);
  });

  it("offers a new search once the proposal has a newer revision", async () => {
    const calls = mockApi({
      ...owner,
      "GET /api/v1/proposals/p1/literature": literature(
        search({ version_id: "v1", version_number: 1 }),
      ),
      "POST /api/v1/proposal-versions/v2/literature-searches":
        literature(search()),
    });
    const panel = await evidence();

    expect(panel).toHaveTextContent(
      /Out of date: the proposal changed in r2.* after this search ran\./,
    );
    expect(panel).toHaveTextContent(/Ran on r1/);
    fireEvent.click(
      within(panel).getByRole("button", {
        name: "Search again with revision 2",
      }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("region", { name: "Published literature" }),
      ).toHaveTextContent(/Ran on r2/),
    );
    expect(calls.map((call) => call.key)).toContain(
      "POST /api/v1/proposal-versions/v2/literature-searches",
    );
  });

  it("explains a search that couldn't run, with a reference", async () => {
    mockApi({
      ...owner,
      "GET /api/v1/proposals/p1/literature": literature(
        search({
          status: "failed",
          failure_kind: "unavailable",
          failure_reference: "7F3A21C0",
          total_results: null,
          works: [],
        }),
      ),
    });
    const panel = await evidence();

    expect(panel).toHaveTextContent(
      "OpenAlex couldn't be reached. Nothing was changed. Reference: 7F3A21C0",
    );
    expect(
      within(panel).getByRole("button", { name: "Try again" }),
    ).toBeEnabled();
    expect(
      screen.queryByRole("region", { name: "About this search" }),
    ).toBeNull();
  });

  it("says when the daily limit is used up, without offering to retry", async () => {
    mockApi({
      ...owner,
      "GET /api/v1/proposals/p1/literature": literature(
        search({
          status: "failed",
          failure_kind: "rate_limited",
          failure_reference: "7F3A21C0",
          total_results: null,
          works: [],
        }),
      ),
    });
    const panel = await evidence();

    expect(panel).toHaveTextContent(
      "OpenAlex's daily limit for this site is used up. Try again tomorrow.",
    );
    expect(within(panel).queryByRole("button")).toBeNull();
  });

  it("suggests more specific keywords when nothing was found", async () => {
    mockApi({
      ...owner,
      "GET /api/v1/proposals/p1/literature": literature(
        search({ total_results: 0, works: [] }),
      ),
    });
    const panel = await evidence();

    expect(panel).toHaveTextContent(
      "OpenAlex found no published works for this title and keywords. More specific keywords may help.",
    );
    expect(
      within(panel).getByRole("button", { name: "Search again" }),
    ).toBeEnabled();
  });

  it("says when searching is turned off on this site", async () => {
    mockApi(owner);
    const panel = await evidence();

    expect(panel).toHaveTextContent(
      "Published literature search is turned off on this site.",
    );
    expect(within(panel).queryByRole("button")).toBeNull();
  });
});
