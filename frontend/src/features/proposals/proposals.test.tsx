import { cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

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
  current_version_number: 2,
  created_at: revisionOne.created_at,
  updated_at: revisionTwo.created_at,
};

const detail: ProposalDetail = {
  ...summary,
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

describe("proposal drafting", () => {
  it("shows a loading state while proposals load", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals": () => new Promise<Response>(() => undefined),
    });

    renderAt("/proposals");

    expect(await screen.findByText("Loading proposals…")).toBeInTheDocument();
  });

  it("shows an empty state with a way to start", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals": () => page([]),
    });

    renderAt("/proposals");

    expect(
      await screen.findByText(/You have no proposals yet/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "New proposal" }),
    ).toBeInTheDocument();
  });

  it("shows a recoverable failure state", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals": [
        () => problem(503, "service_unavailable", "Service unavailable."),
        () => page([summary]),
      ],
    });

    renderAt("/proposals");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Service unavailable.",
    );
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(
      await screen.findByRole("link", { name: summary.title }),
    ).toBeInTheDocument();
  });

  it("lists the current revision and status", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals": () => page([summary]),
    });

    renderAt("/proposals");

    const link = await screen.findByRole("link", { name: summary.title });
    const item = link.closest("li") as HTMLElement;
    expect(item).toHaveTextContent("revision 2");
    expect(item).toHaveTextContent("draft");
    expect(item).toHaveTextContent("Computer Science");
  });

  it("validates a new draft before sending it", async () => {
    const calls = mockApi({ "GET /api/v1/me": researcher });
    renderAt("/proposals/new");

    fireEvent.change(await screen.findByLabelText("Keywords"), {
      target: { value: "Energy, energy" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create draft" }));

    expect(screen.getByText("Enter a title.")).toBeInTheDocument();
    expect(screen.getByText("Keywords must be unique.")).toBeInTheDocument();
    expect(calls.some((call) => call.key === "POST /api/v1/proposals")).toBe(
      false,
    );
  });

  it("shows field errors returned by the server", async () => {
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

    expect(
      await screen.findByText(/abstract: String should have at most 5000/),
    ).toBeInTheDocument();
  });

  it("creates a draft with the CSRF token and opens it", async () => {
    const calls = mockApi({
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
      title: "Mapping campus energy use",
      keywords: ["energy", "sensors"],
    });
  });

  it("shows history and an earlier revision exactly as saved", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "GET /api/v1/proposal-versions/v1": () => json(200, revisionOne),
    });
    renderAt("/proposals/p1");

    expect(await screen.findByText("Revised abstract")).toBeInTheDocument();
    expect(
      screen.getByText(/Status: draft · current revision 2/),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: "Revision 1" }));

    expect(
      await screen.findByRole("heading", { name: "Revision 1" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Original abstract")).toBeInTheDocument();
    expect(screen.getByText(/read-only/)).toBeInTheDocument();
  });

  it("saves a revision against the version being edited", async () => {
    const calls = mockApi({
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
    fireEvent.click(screen.getByRole("button", { name: "Save revision" }));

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
