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
import { noChecks } from "../../test/evidence";
import type { RoleAssignment } from "../identity/api";
import type {
  ProposalDecision,
  ProposalDetail,
  ProposalSummary,
} from "../proposals/api";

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
const researcher = () => json(200, me());

const summary: ProposalSummary = {
  id: "p1",
  title: "Low-cost sensor networks for campus energy demand",
  research_type: "MASTERS_THESIS",
  status: "submitted",
  department: { id: "cs", code: "CS", name: "Computer Science" },
  owner: { id: "u1", display_name: "Rui Researcher" },
  current_version_number: 1,
  created_at: "2026-09-20T10:00:00Z",
  updated_at: "2026-09-25T10:40:00Z",
  submitted_at: "2026-09-25T10:40:00Z",
  submitted_version_number: 1,
  decided_at: null,
  semester: null,
};

const detail: ProposalDetail = {
  ...summary,
  research_work: null,
  current_revision: {
    id: "v1",
    proposal_id: "p1",
    version_number: 1,
    title: summary.title,
    abstract: "Campus buildings use most of the university's energy.",
    keywords: ["energy demand"],
    methodology_summary: "Six-week deployment of 40 sensor nodes.",
    created_by: "u1",
    created_at: "2026-09-25T10:00:00Z",
  },
  revisions: [
    {
      id: "v1",
      version_number: 1,
      title: summary.title,
      created_at: "2026-09-25T10:00:00Z",
    },
  ],
};

const work = {
  id: "w1",
  title: summary.title,
  status: "active",
  proposal_version_id: "v1",
  created_at: "2026-09-26T09:00:00Z",
};

function decision(overrides: Partial<ProposalDecision> = {}): ProposalDecision {
  return {
    id: "d1",
    proposal_id: "p1",
    version_id: "v1",
    version_number: 1,
    decision: "approve",
    rationale: null,
    decided_by: { id: "u5", display_name: "Cora Coordinator" },
    decided_by_role: "department_coordinator",
    previous_status: "submitted",
    next_status: "approved",
    policy_version: "v1-implementation-policies@2026-09-21",
    decided_at: "2026-09-26T09:00:00Z",
    research_work: null,
    ...overrides,
  };
}

const approved = decision({ research_work: work });
const requested = decision({
  decision: "request_revision",
  next_status: "revision_requested",
  rationale: "Explain how occupancy data will be anonymised.",
});
const rejected = decision({
  decision: "reject",
  next_status: "rejected",
  rationale: "The same study already ran last year.",
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function decisionPanel() {
  return screen.findByRole("region", { name: "Decision" });
}

describe("recording a decision", () => {
  it("approves the submitted revision with the CSRF token and shows the record", async () => {
    const calls = mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/proposals/p1": [
        () => json(200, detail),
        () => json(200, { ...detail, status: "approved", research_work: work }),
      ],
      "GET /api/v1/proposals/p1/decisions": [
        () => json(200, { items: [] }),
        () => json(200, { items: [approved] }),
      ],
      "GET /api/v1/proposal-analyses": noChecks,
      "POST /api/v1/proposal-versions/v1/reviews": () => json(201, approved),
    });
    renderAt("/review-queue/p1");

    const panel = await decisionPanel();
    expect(panel).toHaveTextContent("This decision is final.");
    fireEvent.click(
      within(panel).getByRole("button", { name: "Approve revision 1" }),
    );

    const recorded = await screen.findByText(/Research work created/);
    expect(recorded).toHaveTextContent(summary.title);
    const post = calls.find(
      (call) => call.key === "POST /api/v1/proposal-versions/v1/reviews",
    );
    expect(header(post?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      decision: "approve",
      rationale: null,
    });
  });

  it("requires a rationale before rejecting and sends nothing without one", async () => {
    const calls = mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "GET /api/v1/proposals/p1/decisions": () => json(200, { items: [] }),
      "GET /api/v1/proposal-analyses": noChecks,
    });
    renderAt("/review-queue/p1");

    const panel = await decisionPanel();
    fireEvent.click(within(panel).getByRole("radio", { name: "Reject" }));
    expect(panel).toHaveTextContent("Rejecting closes the proposal.");
    fireEvent.click(
      within(panel).getByRole("button", { name: "Reject revision 1" }),
    );

    const summaryBox = await screen.findByRole("alert");
    expect(summaryBox).toHaveTextContent(
      "Explain the decision in at least 10 characters.",
    );
    expect(document.activeElement).toBe(summaryBox);
    expect(within(panel).getByRole("textbox")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(calls.some((call) => call.key.startsWith("POST"))).toBe(false);
  });

  it("sends a revision request with its rationale", async () => {
    const calls = mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "GET /api/v1/proposals/p1/decisions": () => json(200, { items: [] }),
      "GET /api/v1/proposal-analyses": noChecks,
      "POST /api/v1/proposal-versions/v1/reviews": () => json(201, requested),
    });
    renderAt("/review-queue/p1");

    const panel = await decisionPanel();
    fireEvent.click(
      within(panel).getByRole("radio", { name: "Request revision" }),
    );
    fireEvent.change(within(panel).getByRole("textbox"), {
      target: { value: "Explain how occupancy data will be anonymised." },
    });
    expect(panel).toHaveTextContent("46 of 2,000");
    fireEvent.click(
      within(panel).getByRole("button", { name: "Request revision" }),
    );

    await vi.waitFor(() =>
      expect(calls.some((call) => call.key.startsWith("POST"))).toBe(true),
    );
    const post = calls.find((call) => call.key.startsWith("POST"));
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      decision: "request_revision",
      rationale: "Explain how occupancy data will be anonymised.",
    });
  });

  it("explains a conflict when the revision was already decided", async () => {
    mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "GET /api/v1/proposals/p1/decisions": () => json(200, { items: [] }),
      "GET /api/v1/proposal-analyses": noChecks,
      "POST /api/v1/proposal-versions/v1/reviews": () =>
        problem(
          409,
          "proposal_already_decided",
          "This revision already has a recorded decision.",
        ),
    });
    renderAt("/review-queue/p1");

    const panel = await decisionPanel();
    fireEvent.click(
      within(panel).getByRole("button", { name: "Approve revision 1" }),
    );

    expect(
      await within(panel).findByText(
        "This revision already has a recorded decision.",
      ),
    ).toBeInTheDocument();
  });
});

describe("review queue tabs", () => {
  it("lists returned and decided proposals in their own tabs", async () => {
    const byStatus = (url: URL) => {
      const statuses = url.searchParams.getAll("status");
      const items = statuses.includes("revision_requested")
        ? [
            {
              ...summary,
              id: "p2",
              title: "Returned proposal",
              status: "revision_requested",
            },
          ]
        : statuses.includes("approved")
          ? [
              {
                ...summary,
                id: "p3",
                title: "Approved proposal",
                status: "approved",
                decided_at: "2026-09-26T09:00:00Z",
                semester: null,
              },
            ]
          : [summary];
      return json(200, { items, page: 1, page_size: 100, total: items.length });
    };
    mockApi({
      "GET /api/v1/me": coordinator,
      "GET /api/v1/proposals": (_init, url) => byStatus(url),
      "GET /api/v1/proposal-analyses": noChecks,
    });
    renderAt("/review-queue");

    await screen.findByText("1 proposal to review");
    fireEvent.click(
      screen.getByRole("radio", { name: /Awaiting resubmission/ }),
    );
    const returned = (
      await screen.findByRole("link", { name: "Returned proposal" })
    ).closest("li") as HTMLElement;
    expect(returned).toHaveTextContent("Revision requested");
    expect(returned).toHaveTextContent("Waiting for the researcher");
    fireEvent.click(screen.getByRole("radio", { name: /Decided/ }));
    const done = (
      await screen.findByRole("link", { name: "Approved proposal" })
    ).closest("li") as HTMLElement;
    expect(done).toHaveTextContent("Approved");
    expect(
      [...done.querySelectorAll("time")].map((time) =>
        time.getAttribute("datetime"),
      ),
    ).toContain("2026-09-26T09:00:00Z");
  });
});

describe("the researcher's view of a decision", () => {
  it("shows the requested changes and offers to resubmit", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () =>
        json(200, { ...detail, status: "revision_requested" }),
      "GET /api/v1/proposals/p1/decisions": () =>
        json(200, { items: [requested] }),
      "GET /api/v1/proposal-analyses": noChecks,
    });
    renderAt("/proposals/p1");

    const feedback = (await screen.findByText(/Changes requested on/)).closest(
      "section",
    ) as HTMLElement;
    expect(feedback).toHaveTextContent(
      "Cora Coordinator, Department Coordinator",
    );
    expect(feedback).toHaveTextContent(
      "Explain how occupancy data will be anonymised.",
    );
    expect(
      screen.getByRole("link", { name: "Resubmit for review" }),
    ).toHaveAttribute("href", "/proposals/p1/submit");
    expect(
      screen.getByRole("link", { name: "Edit draft" }),
    ).toBeInTheDocument();
  });

  it("shows an approval with the research work it created", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () =>
        json(200, { ...detail, status: "approved", research_work: work }),
      "GET /api/v1/proposals/p1/decisions": () =>
        json(200, { items: [approved] }),
      "GET /api/v1/proposal-analyses": noChecks,
    });
    renderAt("/proposals/p1");

    const notice = (await screen.findByText("Approved.")).closest(
      ".notice",
    ) as HTMLElement;
    expect(notice).toHaveTextContent(
      `It is now an active research work, “${summary.title}”.`,
    );
    expect(
      within(notice).getByRole("link", { name: summary.title }),
    ).toHaveAttribute("href", "/research-works/w1");
    expect(screen.queryByRole("link", { name: "Edit draft" })).toBeNull();
    // Only the owner and the department's coordinators can read it until RM-025.
    expect(
      screen.getAllByText(/You and your department coordinator can see it/)
        .length,
    ).toBeGreaterThan(0);
    expect(screen.queryByText(/organizational scope/)).toBeNull();
  });

  it("shows a rejection with its reason and a way forward", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () =>
        json(200, { ...detail, status: "rejected" }),
      "GET /api/v1/proposals/p1/decisions": () =>
        json(200, { items: [rejected] }),
      "GET /api/v1/proposal-analyses": noChecks,
    });
    renderAt("/proposals/p1");

    const notice = (await screen.findByText("Rejected.")).closest(
      ".notice",
    ) as HTMLElement;
    expect(notice).toHaveTextContent("The same study already ran last year.");
    expect(
      within(notice).getByRole("link", { name: "Start a new proposal" }),
    ).toHaveAttribute("href", "/proposals/new");
  });

  it("asks for a new revision before resubmitting", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": [
        () => json(200, { ...detail, status: "revision_requested" }),
      ],
    });
    renderAt("/proposals/p1/submit");

    expect(
      await screen.findByText("Save your changes first."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Edit the proposal" }),
    ).toHaveAttribute("href", "/proposals/p1/edit");
    cleanup();

    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () =>
        json(200, {
          ...detail,
          status: "revision_requested",
          current_version_number: 2,
          current_revision: {
            ...detail.current_revision,
            id: "v2",
            version_number: 2,
          },
        }),
    });
    renderAt("/proposals/p1/submit");

    expect(
      await screen.findByRole("button", {
        name: "Resubmit revision 2 for review",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 1, name: "Resubmit for review" }),
    ).toBeInTheDocument();
  });
});
