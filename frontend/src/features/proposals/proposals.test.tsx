import {
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { noChecks } from "../../test/evidence";

import { header, json, me, mockApi, problem, renderAt } from "../../test/api";
import type { ProposalDetail, ProposalSummary } from "./api";

const researcher = () => json(200, me());

const revisionOne = {
  id: "v1",
  proposal_id: "p1",
  version_number: 1,
  title: "Mapping campus energy use",
  abstract: "Original abstract",
  keywords: ["energy"],
  methodology_summary: "Sensors",
  created_by: "u1",
  created_at: "2026-09-20T10:00:00Z",
};

const revisionTwo = {
  ...revisionOne,
  id: "v2",
  version_number: 2,
  title: "Mapping campus energy demand",
  abstract: "Revised abstract",
  created_at: "2026-09-21T10:00:00Z",
};

const summary: ProposalSummary = {
  id: "p1",
  title: revisionTwo.title,
  research_type: "BSC_PROJECT",
  status: "draft",
  department: { id: "cs", code: "CS", name: "Computer Science" },
  owner: { id: "u1", display_name: "Rui Researcher" },
  submitted_at: null,
  submitted_version_number: null,
  decided_at: null,
  semester: {
    id: "s-fall",
    name: "Fall 2026",
    academic_period_code: "2026-27",
  },
  current_version_number: 2,
  created_at: revisionOne.created_at,
  updated_at: revisionTwo.created_at,
};

const secondSummary: ProposalSummary = {
  ...summary,
  id: "p2",
  title: "Edge models for indoor air quality",
  research_type: "MASTERS_THESIS",
  current_version_number: 1,
};

const detail: ProposalDetail = {
  ...summary,
  research_work: null,
  current_revision: revisionTwo,
  revisions: [revisionOne, revisionTwo].map(
    ({ id, version_number, title, created_at }) => ({
      id,
      version_number,
      title,
      created_at,
    }),
  ),
};

const created: ProposalDetail = {
  ...detail,
  title: revisionOne.title,
  current_version_number: 1,
  current_revision: revisionOne,
  revisions: [detail.revisions[0]],
};

const page = (items: ProposalSummary[]) =>
  json(200, { items, page: 1, page_size: 100, total: items.length });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("proposal list", () => {
  it("shows a loading skeleton while proposals load", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals": () => new Promise<Response>(() => undefined),
    });

    renderAt("/proposals");

    expect(await screen.findByText("Loading proposals…")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Loading proposals…");
  });

  it("shows an empty state with a way to start", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals": () => page([]),
    });

    renderAt("/proposals");

    expect(
      await screen.findByRole("heading", { name: "You have no proposals yet" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Start a proposal" }),
    ).toHaveAttribute("href", "/proposals/new");
    expect(
      screen.queryByRole("link", { name: "New proposal" }),
    ).not.toBeInTheDocument();
  });

  it("shows a recoverable failure state with its reference", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals": [
        () => problem(503, "service_unavailable", "Service unavailable."),
        () => page([summary]),
      ],
    });

    renderAt("/proposals");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Your proposals couldn't be loaded");
    expect(alert).toHaveTextContent("Service unavailable.");
    expect(alert).toHaveTextContent("Reference: req-1");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByRole("link", { name: summary.title }),
    ).toBeInTheDocument();
  });

  it("lists the current revision, status and who can see it", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals": () => page([summary]),
    });

    renderAt("/proposals");

    const link = await screen.findByRole("link", { name: summary.title });
    const item = link.closest("li") as HTMLElement;
    expect(item).toHaveTextContent("revision 2");
    expect(item).toHaveTextContent("Draft");
    expect(item).toHaveTextContent("Computer Science");
    expect(item).toHaveTextContent("Who can see it: Only you");
    expect(screen.getByText("Who can see a proposal")).toBeInTheDocument();
    expect(screen.getByText("Submitted or in review")).toBeInTheDocument();
  });

  it("filters proposals by status and title", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals": () => page([summary, secondSummary]),
    });
    renderAt("/proposals");

    const list = await screen.findByRole("list", { name: "Proposals" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);

    fireEvent.click(screen.getByRole("radio", { name: "Submitted 0" }));
    expect(
      screen.getByRole("heading", { name: "No proposals match" }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show all proposals" }));
    expect(screen.getByRole("radio", { name: "All 2" })).toBeChecked();

    fireEvent.change(screen.getByLabelText("Filter by title"), {
      target: { value: "INDOOR" },
    });
    expect(
      within(screen.getByRole("list", { name: "Proposals" })).getAllByRole(
        "listitem",
      ),
    ).toHaveLength(1);
    expect(
      screen.getByRole("link", { name: secondSummary.title }),
    ).toBeInTheDocument();
  });
});

describe("proposal drafting", () => {
  it("validates a new draft before sending it", async () => {
    const calls = mockApi({ "GET /api/v1/me": researcher });
    renderAt("/proposals/new");

    fireEvent.change(await screen.findByLabelText("Keywords"), {
      target: { value: "Energy, energy" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create draft" }));

    expect(await screen.findByText("Enter a title.")).toBeInTheDocument();
    expect(screen.getByText("Keywords must be unique.")).toBeInTheDocument();
    const summaryBox = screen.getByRole("alert");
    expect(summaryBox).toHaveTextContent("Fix 2 problems before saving");
    expect(summaryBox).toHaveFocus();
    expect(screen.getByLabelText("Title")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(screen.getByLabelText("Title")).toHaveAccessibleDescription(
      "Enter a title.",
    );

    fireEvent.click(
      within(summaryBox).getByRole("link", { name: "Title: Enter a title." }),
    );
    expect(screen.getByLabelText("Title")).toHaveFocus();
    expect(calls.some((call) => call.key === "POST /api/v1/proposals")).toBe(
      false,
    );
  });

  it("shows field errors returned by the server beside the field", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "POST /api/v1/proposals": () =>
        json(422, {
          error: {
            code: "validation_failed",
            message: "The request contains invalid fields.",
            details: {
              field_errors: [
                {
                  field: "body.abstract",
                  message: "String should have at most 5000 characters",
                  type: "string_too_long",
                },
              ],
            },
            request_id: "req-1",
          },
        }),
    });
    renderAt("/proposals/new");

    fireEvent.change(await screen.findByLabelText("Title"), {
      target: { value: "A title" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create draft" }));

    const link = await screen.findByRole("link", {
      name: "Abstract: String should have at most 5000 characters",
    });
    expect(screen.getByRole("alert")).toContainElement(link);
    await waitFor(() => expect(screen.getByRole("alert")).toHaveFocus());
    expect(screen.getByLabelText("Abstract")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(screen.getByLabelText("Abstract")).toHaveAccessibleDescription(
      "String should have at most 5000 characters",
    );
  });

  it("creates a draft with the CSRF token and opens it", async () => {
    const calls = mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": researcher,
      "POST /api/v1/proposals": () => json(201, created),
      "GET /api/v1/proposals": () => page([]),
      "GET /api/v1/proposals/p1": () => json(200, created),
    });
    renderAt("/proposals/new");

    fireEvent.change(await screen.findByLabelText("Title"), {
      target: { value: "  Mapping campus energy use " },
    });
    fireEvent.change(screen.getByLabelText("Keywords"), {
      target: { value: "energy, , sensors" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create draft" }));

    expect(
      await screen.findByRole("heading", { name: revisionOne.title }),
    ).toBeInTheDocument();
    const create = calls.find((call) => call.key === "POST /api/v1/proposals");
    expect(header(create?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(JSON.parse(String(create?.init?.body))).toMatchObject({
      research_type: "BSC_PROJECT",
      // The semester containing today is pre-selected (RM-105).
      semester_id: "s-fall",
      title: "Mapping campus energy use",
      keywords: ["energy", "sensors"],
    });
  });

  it("offers current and upcoming semesters and sends the one chosen", async () => {
    const calls = mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": researcher,
      "POST /api/v1/proposals": () => json(201, created),
      "GET /api/v1/proposals": () => page([]),
      "GET /api/v1/proposals/p1": () => json(200, created),
    });
    renderAt("/proposals/new");

    const semester = await screen.findByLabelText("Semester");
    expect(semester).toHaveValue("s-fall");
    expect(semester).toHaveAccessibleDescription(
      "When the work is carried out. You can change it until the proposal is approved.",
    );
    expect(
      within(semester)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["Spring 2027 · 2026-27", "Fall 2026 · 2026-27"]);
    const listed = calls.find((call) => call.key === "GET /api/v1/semesters");
    expect(listed).toBeDefined();
    fireEvent.change(semester, { target: { value: "s-spring" } });
    fireEvent.change(screen.getByLabelText("Title"), {
      target: { value: "Mapping campus energy use" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create draft" }));

    await screen.findByRole("heading", { name: revisionOne.title });
    const create = calls.find((call) => call.key === "POST /api/v1/proposals");
    expect(JSON.parse(String(create?.init?.body))).toMatchObject({
      semester_id: "s-spring",
    });
  });

  it("says so when no semester is open for proposals", async () => {
    mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": researcher,
      "GET /api/v1/semesters": () => json(200, { items: [] }),
    });
    renderAt("/proposals/new");

    expect(
      await screen.findByText("No semester is open for proposals"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create draft" })).toBeNull();
  });

  it("saves the semester and the revision in one request", async () => {
    const calls = mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "POST /api/v1/proposals/p1/versions": () =>
        problem(
          409,
          "stale_revision",
          "A newer revision was saved. Reload the proposal before saving.",
        ),
    });
    renderAt("/proposals/p1/edit");

    fireEvent.change(await screen.findByLabelText("Semester"), {
      target: { value: "s-spring" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save as revision 3" }));

    // A failed save changes nothing, the semester included.
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A newer revision was saved.",
    );
    const save = calls.find(
      (call) => call.key === "POST /api/v1/proposals/p1/versions",
    );
    expect(JSON.parse(String(save?.init?.body))).toMatchObject({
      base_version_number: 2,
      semester_id: "s-spring",
    });
    expect(header(save?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(calls.some((call) => call.key.startsWith("PUT "))).toBe(false);
  });

  it("leaves the semester out of a save that keeps it", async () => {
    const calls = mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "POST /api/v1/proposals/p1/versions": () => json(201, detail),
      "GET /api/v1/proposals": () => page([]),
    });
    renderAt("/proposals/p1/edit");

    fireEvent.change(await screen.findByLabelText("Abstract"), {
      target: { value: "A sharper abstract" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save as revision 3" }));

    await waitFor(() =>
      expect(
        calls.some((call) => call.key === "POST /api/v1/proposals/p1/versions"),
      ).toBe(true),
    );
    const save = calls.find(
      (call) => call.key === "POST /api/v1/proposals/p1/versions",
    );
    expect(JSON.parse(String(save?.init?.body))).not.toHaveProperty(
      "semester_id",
    );
  });

  it("shows history and an earlier revision exactly as saved", async () => {
    mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "GET /api/v1/proposal-versions/v1": () => json(200, revisionOne),
    });
    renderAt("/proposals/p1");

    expect(await screen.findByText("Revised abstract")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 1, name: revisionTwo.title }),
    ).toBeInTheDocument();
    expect(screen.getByText("Draft")).toBeInTheDocument();
    expect(screen.getAllByText(/Only you can see it/).length).toBeGreaterThan(
      0,
    );
    fireEvent.click(screen.getByRole("link", { name: "View revision 1" }));

    expect(
      await screen.findByRole("heading", { name: "Revision 1" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Original abstract")).toBeInTheDocument();
    expect(screen.getByText(/read-only/)).toBeInTheDocument();
  });

  it("lists every revision with its exact time in the full history", async () => {
    mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
    });
    renderAt("/proposals/p1");

    fireEvent.click(
      await screen.findByRole("button", { name: "Show full history" }),
    );

    const history = await screen.findByRole("tabpanel", {
      name: "Full history",
    });
    const entries = within(history).getAllByRole("listitem");
    expect(entries).toHaveLength(2);
    expect(entries[0]).toHaveTextContent("current revision");
    expect(entries[1]).toHaveTextContent(revisionOne.title);
    expect(
      within(entries[1]).getByRole("link", { name: "View revision 1" }),
    ).toBeInTheDocument();
    expect(entries[1].querySelector("time")).toHaveAttribute(
      "datetime",
      revisionOne.created_at,
    );
  });

  it("saves a revision against the version being edited", async () => {
    const calls = mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "POST /api/v1/proposals/p1/versions": () =>
        problem(
          409,
          "stale_revision",
          "A newer revision was saved. Reload the proposal before saving.",
        ),
    });
    renderAt("/proposals/p1/edit");

    fireEvent.change(await screen.findByLabelText("Abstract"), {
      target: { value: "Edited in an old tab" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save as revision 3" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A newer revision was saved.",
    );
    expect(
      screen.getByRole("button", { name: "Load the latest revision" }),
    ).toBeInTheDocument();
    const save = calls.find(
      (call) => call.key === "POST /api/v1/proposals/p1/versions",
    );
    expect(JSON.parse(String(save?.init?.body))).toMatchObject({
      base_version_number: 2,
      abstract: "Edited in an old tab",
    });
  });

  it("does not reveal proposals the server will not show", async () => {
    mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/other": () =>
        problem(404, "not_found", "Resource not found."),
    });

    renderAt("/proposals/other");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Proposal not found.",
    );
  });
});

describe("proposal submission", () => {
  const submittedDetail: ProposalDetail = {
    ...detail,
    status: "submitted",
    submitted_at: "2026-09-22T09:30:00Z",
    submitted_version_number: 2,
  };

  it("reviews a complete draft and submits its exact current revision", async () => {
    let submitted = false;
    const calls = mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () =>
        json(200, submitted ? submittedDetail : detail),
      "POST /api/v1/proposals/p1/submit": () => {
        submitted = true;
        return json(200, submittedDetail);
      },
      "GET /api/v1/proposals": () => page([]),
    });
    renderAt("/proposals/p1");

    fireEvent.click(
      await screen.findByRole("link", { name: "Submit for review" }),
    );
    const checks = (
      await screen.findByRole("heading", { name: "What will be sent" })
    ).closest("section") as HTMLElement;
    expect(within(checks).getAllByText("Added")).toHaveLength(4);
    expect(
      screen.getByText(/department coordinator can read/),
    ).toHaveTextContent("revision 2");
    fireEvent.click(
      screen.getByRole("button", { name: "Submit revision 2 for review" }),
    );

    expect(
      await screen.findByText("Submitted for review."),
    ).toBeInTheDocument();
    const submit = calls.find(
      (call) => call.key === "POST /api/v1/proposals/p1/submit",
    );
    expect(header(submit?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(JSON.parse(String(submit?.init?.body))).toEqual({
      base_version_number: 2,
    });
    expect(screen.getByText("Submitted")).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: "Edit draft" }),
    ).not.toBeInTheDocument();
  });

  it("lists what is missing and sends nothing", async () => {
    const incomplete: ProposalDetail = {
      ...detail,
      current_revision: {
        ...revisionTwo,
        abstract: "",
        methodology_summary: "  ",
      },
    };
    const calls = mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, incomplete),
    });
    renderAt("/proposals/p1/submit");

    const checks = (
      await screen.findByRole("heading", { name: "What will be sent" })
    ).closest("section") as HTMLElement;
    expect(within(checks).getAllByText("Missing")).toHaveLength(2);
    fireEvent.click(
      screen.getByRole("button", { name: "Submit revision 2 for review" }),
    );

    const summary = await screen.findByRole("alert");
    expect(summary).toHaveTextContent("Fix 2 problems before submitting");
    expect(summary).toHaveTextContent("Add an abstract before submitting.");
    expect(summary).toHaveTextContent(
      "Add a methodology summary before submitting.",
    );
    expect(summary).toHaveFocus();
    expect(calls.some((call) => call.key.startsWith("POST"))).toBe(false);
  });

  it("shows the server's completeness errors", async () => {
    mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "POST /api/v1/proposals/p1/submit": () =>
        json(422, {
          error: {
            code: "proposal_incomplete",
            message: "Complete the proposal before submitting it.",
            details: {
              field_errors: [
                {
                  field: "keywords",
                  message: "Add at least one keyword before submitting.",
                },
              ],
            },
            request_id: "req-1",
          },
        }),
    });
    renderAt("/proposals/p1/submit");

    fireEvent.click(
      await screen.findByRole("button", {
        name: "Submit revision 2 for review",
      }),
    );

    const summary = await screen.findByRole("alert");
    expect(summary).toHaveTextContent("Fix 1 problem before submitting");
    expect(summary).toHaveTextContent(
      "Add at least one keyword before submitting.",
    );
  });

  it("offers the latest revision after a stale submission", async () => {
    mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "POST /api/v1/proposals/p1/submit": () =>
        problem(
          409,
          "stale_revision",
          "A newer revision was saved. Reload the proposal before saving.",
        ),
    });
    renderAt("/proposals/p1/submit");

    fireEvent.click(
      await screen.findByRole("button", {
        name: "Submit revision 2 for review",
      }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A newer revision was saved.",
    );
    expect(
      screen.getByRole("button", { name: "Load the latest revision" }),
    ).toBeInTheDocument();
  });

  it("does not offer submission or editing once submitted", async () => {
    mockApi({
      "GET /api/v1/proposal-analyses": noChecks,
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, submittedDetail),
    });
    renderAt("/proposals/p1/submit");

    expect(
      await screen.findByText("This proposal was already submitted."),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Submit revision/ }),
    ).not.toBeInTheDocument();
    cleanup();

    renderAt("/proposals/p1/edit");
    expect(
      await screen.findByText("Submitted proposals can't be edited."),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Title")).not.toBeInTheDocument();
  });

  it("shows the submission and who can see it in the list", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals": () =>
        page([
          {
            ...summary,
            status: "submitted",
            submitted_at: "2026-09-22T09:30:00Z",
            submitted_version_number: 2,
          },
        ]),
    });
    renderAt("/proposals");

    const link = await screen.findByRole("link", { name: summary.title });
    const item = link.closest("li") as HTMLElement;
    expect(item).toHaveTextContent("Submitted");
    expect(item).toHaveTextContent("You submitted");
    expect(item).toHaveTextContent("Who can see it: You and your coordinator");
  });
});
