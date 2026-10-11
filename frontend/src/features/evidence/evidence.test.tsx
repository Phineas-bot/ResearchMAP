import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  header,
  json,
  me,
  mockApi,
  problem,
  renderAt,
  role,
} from "../../test/api";
import { check, latest, match, report } from "../../test/evidence";
import type { RoleAssignment } from "../identity/api";
import type { ProposalDetail, ProposalSummary } from "../proposals/api";

const summary: ProposalSummary = {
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
};

const detail: ProposalDetail = {
  ...summary,
  research_work: null,
  current_revision: {
    id: "v2",
    proposal_id: "p1",
    version_number: 2,
    title: summary.title,
    abstract: "Campus buildings use most of the university's energy.",
    keywords: ["energy demand", "sensor networks"],
    methodology_summary: "Six-week deployment of 40 sensor nodes.",
    created_by: "u1",
    created_at: summary.updated_at,
  },
  revisions: [
    {
      id: "v1",
      version_number: 1,
      title: summary.title,
      created_at: summary.created_at,
    },
    {
      id: "v2",
      version_number: 2,
      title: summary.title,
      created_at: summary.updated_at,
    },
  ],
};

const researcher = () => json(200, me());

const coordinatorRole: RoleAssignment = role(
  "department_coordinator",
  "Department Coordinator",
  "a-coordinate",
);
const coordinator = () =>
  json(
    200,
    me({
      user: { id: "u5", email: "cora@researchmap.test", display_name: "Cora" },
      active_role: coordinatorRole,
      roles: [coordinatorRole],
      capabilities: ["workspace.department", "users.read_scoped"],
    }),
  );

const submittedDetail: ProposalDetail = {
  ...detail,
  status: "submitted",
  submitted_at: "2026-09-25T09:40:00Z",
  submitted_version_number: 2,
  decided_at: null,
  semester: null,
  owner: { id: "u9", display_name: "Tomás Reyes" },
};

const departmentCheck = check({
  scope: "department",
  origin: "submission",
  requested_by: null,
  provenance: {
    ...check().provenance!,
    corpus: {
      definition: "department-submitted-v1",
      size: 6,
      digest: "e".repeat(64),
      department_name: "Computer Science",
    },
  },
});

const pending = check({
  state: "queued",
  completed_at: null,
  provenance: null,
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function panel() {
  return screen.findByRole("region", { name: "Related-work check" });
}

describe("related-work check beside a researcher's proposal", () => {
  it("offers a check that has not run, runs it with the CSRF token and shows it running", async () => {
    const calls = mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "GET /api/v1/proposal-analyses": [
        latest("p1", null),
        latest("p1", pending),
      ],
      "POST /api/v1/proposal-versions/v2/analyses": () => json(202, pending),
    });
    renderAt("/proposals/p1");

    const notRun = await panel();
    expect(notRun).toHaveTextContent(
      /Compares r2.*with the other proposals you can open\. It usually takes under a minute\./,
    );
    expect(notRun).toHaveTextContent(
      "Informs review. It never approves or rejects a proposal.",
    );
    fireEvent.click(
      within(notRun).getByRole("button", { name: "Run on revision 2" }),
    );

    expect(
      await screen.findByText(/This panel updates when it finishes\./),
    ).toBeInTheDocument();
    const post = calls.find(
      (call) => call.key === "POST /api/v1/proposal-versions/v2/analyses",
    );
    expect(header(post?.init, "X-CSRF-Token")).toBe("csrf-123");
  });

  it("summarizes a finished check and opens its report in the Evidence tab", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "GET /api/v1/proposal-analyses": latest("p1", check()),
      "GET /api/v1/proposal-versions/v2/analysis": () => json(200, report()),
    });
    renderAt("/proposals/p1");

    const ready = await panel();
    expect(
      await within(ready).findByText(
        "Compared with your 2 other proposals. The closest overlap is in topic (campus buildings, demand), less in method.",
      ),
    ).toBeInTheDocument();
    expect(ready).toHaveTextContent(/Ran on r2/);
    fireEvent.click(within(ready).getByRole("button", { name: "View report" }));

    const tab = await screen.findByRole("tabpanel", { name: /Evidence/ });
    const list = await within(tab).findByRole("list", {
      name: "Closest proposals",
    });
    expect(within(list).getAllByRole("link")).toHaveLength(2);
    const first = within(tab).getByRole("link", {
      name: "1. Forecasting electricity demand in campus buildings",
    });
    expect(first).toHaveAttribute("href", "/proposals/p2/revisions/v7");
    const card = first.closest("li") as HTMLElement;
    expect(card).toHaveTextContent("similarity 0.78");
    expect(card).toHaveTextContent("Both mention campus buildings, demand");
    expect(card).toHaveTextContent("Both mention meter readings");
    expect(
      within(card).getByRole("list", { name: "Shared keywords" }),
    ).toHaveTextContent("energy demand");
    expect(card).toHaveTextContent(
      "BSc project; this proposal is a Master's thesis",
    );
    expect(card).toHaveTextContent(/Saved r1/);
    expect(card).toHaveTextContent(
      "Facilities staff only see monthly electricity bills",
    );
    const second = within(tab)
      .getByRole("link", { name: /Book recommendations/ })
      .closest("li") as HTMLElement;
    expect(second).toHaveTextContent("No methodology summary to compare");
    expect(second).toHaveTextContent("No shared keywords");
    expect(second).toHaveTextContent("No shared terms");
    expect(second).toHaveTextContent("Master's thesis, like this proposal");
    expect(tab).toHaveTextContent("There is no pass mark.");

    const about = screen
      .getByText("About this check")
      .closest("details") as HTMLElement;
    expect(about).toHaveTextContent(/Modelall-MiniLM-L6-v2 1110a24/);
    expect(about).toHaveTextContent("Visible toOnly you.");
    expect(about).toHaveTextContent("Started byYou");
    expect(about).toHaveTextContent(
      "RankingVersion 1. Topic counts most, then method, then shared keywords.",
    );
    expect(about).toHaveTextContent(
      /Compared with2 of your other proposals, as of/,
    );
    expect(
      screen.getByText("No earlier runs of this revision."),
    ).toBeInTheDocument();
  });

  it("says a check is out of date after a newer revision", async () => {
    const older = check({
      version_id: "v1",
      version_number: 1,
      out_of_date: true,
    });
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "GET /api/v1/proposal-analyses": latest("p1", older),
      "GET /api/v1/proposal-versions/v1/analysis": () =>
        json(200, report({}, older)),
    });
    renderAt("/proposals/p1");

    const stale = await panel();
    expect(stale).toHaveTextContent(
      /Out of date: the proposal changed in r2.*after this check ran\./,
    );
    expect(
      within(stale).getByRole("button", { name: "Run again on revision 2" }),
    ).toBeEnabled();
    expect(
      within(stale).getByRole("button", { name: "View the revision 1 report" }),
    ).toBeInTheDocument();
  });

  it("explains a check that could not run and lets the researcher try again", async () => {
    const calls = mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "GET /api/v1/proposal-analyses": latest(
        "p1",
        check({
          state: "failed",
          completed_at: null,
          provenance: null,
          failure_reference: "7f3a91c2",
        }),
      ),
      "POST /api/v1/proposal-versions/v2/analyses": () => json(202, pending),
    });
    renderAt("/proposals/p1");

    const failed = await panel();
    expect(failed).toHaveTextContent(
      "The check couldn't run, so there are no results.",
    );
    expect(failed).toHaveTextContent("give support this reference: 7f3a91c2");
    fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));

    await vi.waitFor(() =>
      expect(
        calls.some(
          (call) => call.key === "POST /api/v1/proposal-versions/v2/analyses",
        ),
      ).toBe(true),
    );
  });

  it("says when there was nothing to compare with", async () => {
    const alone = check({
      provenance: {
        ...check().provenance!,
        corpus: { ...check().provenance!.corpus, size: 0 },
      },
    });
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "GET /api/v1/proposal-analyses": latest("p1", alone),
      "GET /api/v1/proposal-versions/v2/analysis": () =>
        json(200, report({ matches: [] }, alone)),
    });
    renderAt("/proposals/p1");

    expect(
      await within(await panel()).findByText(
        "There was nothing to compare with. The check only uses proposals you can open, and you have no others yet.",
      ),
    ).toBeInTheDocument();
  });

  it("shows a recoverable failure when checks cannot be loaded", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "GET /api/v1/proposal-analyses": () =>
        problem(500, "internal_error", "Something went wrong on our side."),
    });
    renderAt("/proposals/p1");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Something went wrong on our side.");
    expect(
      within(alert).getByRole("button", { name: "Try again" }),
    ).toBeInTheDocument();
    expect(alert).toHaveTextContent("Reference: req-1");
  });

  it("shows three matches first and the rest on request", async () => {
    const five = [1, 2, 3, 4, 5].map((ordinal) =>
      match({
        ordinal,
        version_id: `v${ordinal + 10}`,
        title: `Related proposal ${ordinal}`,
      }),
    );
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "GET /api/v1/proposal-analyses": latest("p1", check()),
      "GET /api/v1/proposal-versions/v2/analysis": () =>
        json(200, report({ matches: five })),
    });
    renderAt("/proposals/p1");
    fireEvent.click(
      await within(await panel()).findByRole("button", { name: "View report" }),
    );

    const tab = await screen.findByRole("tabpanel", { name: /Evidence/ });
    expect(
      await within(tab).findAllByRole("link", { name: /Related proposal/ }),
    ).toHaveLength(3);
    fireEvent.click(within(tab).getByRole("button", { name: "Show 2 more" }));
    expect(
      within(tab).getAllByRole("link", { name: /Related proposal/ }),
    ).toHaveLength(5);
  });
});

describe("related-work check for a department coordinator", () => {
  it("shows the department check with researcher names and who can see it", async () => {
    mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/proposals/p1": () => json(200, submittedDetail),
      "GET /api/v1/proposal-analyses": latest("p1", departmentCheck),
      "GET /api/v1/proposal-versions/v2/analysis": () =>
        json(
          200,
          report(
            {
              matches: [
                match({
                  researcher_name: "Amina Bello",
                  status: "submitted",
                  submitted_at: "2026-09-12T14:05:00Z",
                  version_number: 2,
                }),
              ],
            },
            departmentCheck,
          ),
        ),
    });
    renderAt("/review-queue/p1");

    const ready = await panel();
    expect(
      await within(ready).findByText(
        /^Compared with 6 other submitted proposals in Computer Science\. The closest overlap is in topic/,
      ),
    ).toBeInTheDocument();
    fireEvent.click(within(ready).getByRole("button", { name: "View report" }));

    const tab = await screen.findByRole("tabpanel", { name: /Evidence/ });
    const link = await within(tab).findByRole("link", {
      name: "1. Forecasting electricity demand in campus buildings",
    });
    expect(link).toHaveAttribute("href", "/review-queue/p2");
    const card = link.closest("li") as HTMLElement;
    expect(card).toHaveTextContent("Amina Bello · BSc project");
    expect(card).toHaveTextContent(/Submitted r2/);
    const about = screen
      .getByText("About this check")
      .closest("details") as HTMLElement;
    expect(about).toHaveTextContent("Started byAutomatically at submission");
    expect(about).toHaveTextContent(
      "Visible toComputer Science coordinators. The researcher runs their own check, against their own proposals.",
    );
    expect(about).toHaveTextContent(
      /Compared with6 submitted proposals in Computer Science, as of/,
    );
  });

  it("shows each queued proposal's check state in the review queue", async () => {
    const queued = (id: string, title: string): ProposalSummary => ({
      ...summary,
      id,
      title,
      status: "submitted",
      submitted_at: "2026-09-25T09:40:00Z",
      submitted_version_number: 1,
    });
    const items = [
      queued("p1", "Ready proposal"),
      queued("p2", "Running proposal"),
      queued("p3", "Stale proposal"),
      queued("p4", "Failed proposal"),
      queued("p5", "Unchecked proposal"),
    ];
    mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/proposals": () =>
        json(200, { items, page: 1, page_size: 100, total: items.length }),
      "GET /api/v1/proposal-analyses": () =>
        json(200, {
          items: [
            { proposal_id: "p1", latest: departmentCheck },
            {
              proposal_id: "p2",
              latest: { ...departmentCheck, state: "running" },
            },
            {
              proposal_id: "p3",
              latest: { ...departmentCheck, out_of_date: true },
            },
            {
              proposal_id: "p4",
              latest: { ...departmentCheck, state: "failed" },
            },
            { proposal_id: "p5", latest: null },
          ],
        }),
    });
    renderAt("/review-queue");

    // The check states arrive after the queue itself.
    await screen.findByText("Couldn't run");
    const row = (title: string) =>
      screen.getByRole("link", { name: title }).closest("li") as HTMLElement;
    expect(row("Ready proposal")).toHaveTextContent("Related work: Ready");
    expect(row("Running proposal")).toHaveTextContent("Related work: Running");
    expect(row("Stale proposal")).toHaveTextContent(
      "Related work: Out of date",
    );
    expect(row("Failed proposal")).toHaveTextContent(
      "Related work: Couldn't run",
    );
    expect(row("Unchecked proposal")).toHaveTextContent(
      "Related work: Not run",
    );
    expect(screen.getByText("Related work")).toBeInTheDocument();
  });
});
