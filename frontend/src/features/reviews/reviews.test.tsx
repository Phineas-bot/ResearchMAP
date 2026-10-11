import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { noChecks } from "../../test/evidence";

import { json, me, mockApi, problem, renderAt, role } from "../../test/api";
import type { RoleAssignment } from "../identity/api";
import type { ProposalDetail, ProposalSummary } from "../proposals/api";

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

const queued: ProposalSummary = {
  id: "p1",
  title: "Federated learning for rural clinic records",
  research_type: "MASTERS_THESIS",
  status: "submitted",
  department: { id: "cs", code: "CS", name: "Computer Science" },
  owner: { id: "u9", display_name: "Tomás Reyes" },
  current_version_number: 1,
  created_at: "2026-09-20T10:00:00Z",
  updated_at: "2026-09-25T10:40:00Z",
  submitted_at: "2026-09-25T10:40:00Z",
  submitted_version_number: 1,
  decided_at: null,
  semester: null,
};

const second: ProposalSummary = {
  ...queued,
  id: "p2",
  title: "Sign language recognition on low-power devices",
  research_type: "BSC_PROJECT",
  owner: { id: "u8", display_name: "Mei Lin" },
};

const queuedDetail: ProposalDetail = {
  ...queued,
  research_work: null,
  current_revision: {
    id: "v1",
    proposal_id: "p1",
    version_number: 1,
    title: queued.title,
    abstract: "Rural clinics keep patient records on separate systems.",
    keywords: ["federated learning", "clinical records"],
    methodology_summary: "Train a shared model without moving records.",
    created_by: "u9",
    created_at: "2026-09-25T10:00:00Z",
  },
  revisions: [
    {
      id: "v1",
      version_number: 1,
      title: queued.title,
      created_at: "2026-09-25T10:00:00Z",
    },
  ],
};

const page = (items: ProposalSummary[]) =>
  json(200, { items, page: 1, page_size: 100, total: items.length });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("review queue", () => {
  it("lists each submitted proposal with its researcher, revision and time", async () => {
    mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": coordinator,
      "GET /api/v1/proposals": () => page([queued]),
    });

    renderAt("/review-queue");

    const link = await screen.findByRole("link", { name: queued.title });
    expect(link).toHaveAttribute("href", "/review-queue/p1");
    const row = link.closest("li") as HTMLElement;
    expect(row).toHaveTextContent("Tomás Reyes");
    expect(within(row).getByText("Master's thesis")).toHaveClass("chip");
    expect(within(row).getByText("revision 1")).toHaveClass("visually-hidden");
    expect(row).toHaveTextContent(/Submitted r1/);
    expect(row.querySelector("time")).toHaveAttribute(
      "datetime",
      queued.submitted_at,
    );
    expect(row).toHaveTextContent("Waiting:");
    expect(screen.getByText("1 proposal to review")).toBeInTheDocument();
    expect(
      screen.getByText(/Drafts and unsubmitted revisions never appear here/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 1, name: "Proposal review queue" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Computer Science · proposals appear here only after/),
    ).toBeInTheDocument();
  });

  it("shows a loading skeleton", async () => {
    mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": coordinator,
      "GET /api/v1/proposals": () => new Promise<Response>(() => undefined),
    });

    renderAt("/review-queue");

    expect(
      await screen.findByText("Loading the review queue…"),
    ).toBeInTheDocument();
  });

  it("explains an empty queue", async () => {
    mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": coordinator,
      "GET /api/v1/proposals": () => page([]),
    });

    renderAt("/review-queue");

    expect(
      await screen.findByRole("heading", {
        name: "No proposals are waiting for review",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Drafts are never shown or counted/),
    ).toBeInTheDocument();
  });

  it("shows a failure with its reference and a retry", async () => {
    mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": coordinator,
      "GET /api/v1/proposals": [
        () => problem(503, "service_unavailable", "Service unavailable."),
        () => page([queued]),
      ],
    });

    renderAt("/review-queue");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The review queue couldn't be loaded");
    expect(alert).toHaveTextContent("Reference: req-1");
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByRole("link", { name: queued.title }),
    ).toBeInTheDocument();
  });

  it("filters by title or researcher", async () => {
    mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": coordinator,
      "GET /api/v1/proposals": () => page([queued, second]),
    });
    renderAt("/review-queue");

    const list = await screen.findByRole("list", {
      name: "Submitted proposals",
    });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    fireEvent.change(screen.getByLabelText("Filter by title or researcher"), {
      target: { value: "mei" },
    });

    expect(
      within(
        screen.getByRole("list", { name: "Submitted proposals" }),
      ).getAllByRole("listitem"),
    ).toHaveLength(1);
    expect(
      screen.getByRole("link", { name: second.title }),
    ).toBeInTheDocument();
  });

  it("opens the submitted revision read-only", async () => {
    mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": coordinator,
      "GET /api/v1/proposals/p1": () => json(200, queuedDetail),
    });

    renderAt("/review-queue/p1");

    expect(
      await screen.findByRole("heading", { level: 1, name: queued.title }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Submitted revision, read-only."),
    ).toBeInTheDocument();
    expect(
      screen.getByText(queuedDetail.current_revision.abstract),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Tomás Reyes · Master's thesis/),
    ).toBeInTheDocument();
    expect(
      within(screen.getByRole("navigation", { name: "Breadcrumb" })).getByRole(
        "link",
        { name: "Review queue" },
      ),
    ).toHaveAttribute("href", "/review-queue");
    expect(
      screen.queryByRole("link", { name: /Edit/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: /Submit/ }),
    ).not.toBeInTheDocument();
  });

  it("does not reveal proposals it may not see", async () => {
    mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": coordinator,
      "GET /api/v1/proposals/p9": () =>
        problem(404, "not_found", "Resource not found."),
    });

    renderAt("/review-queue/p9");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Proposal not found.",
    );
  });

  it("appears in the coordinator's navigation", async () => {
    mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": coordinator,
      "GET /api/v1/proposals": () => page([]),
    });

    renderAt("/review-queue");

    const nav = await screen.findByRole("navigation", { name: "Workspace" });
    expect(
      within(nav).getByRole("link", { name: "Review queue" }),
    ).toHaveAttribute("aria-current", "page");
  });
});
