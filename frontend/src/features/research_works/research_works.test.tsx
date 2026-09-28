import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { header, json, me, mockApi, problem, renderAt } from "../../test/api";
import { researchWork, started, workflowAt } from "../../test/workflows";
import type {
  Workflow,
  WorkflowAction,
  WorkflowEntry,
  WorkflowRole,
} from "./api";

const researcher = () => json(200, me());

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const startDraft: WorkflowAction = {
  code: "START_DRAFT_SUBMISSION",
  label: "Start draft submission",
  to_stage: { code: "DRAFT_SUBMISSION", name: "Draft submission" },
  comment_required: false,
};

const moved: WorkflowEntry = {
  id: "h2",
  revision: 1,
  action: { code: "START_DRAFT_SUBMISSION", label: "Start draft submission" },
  from_stage: { code: "ACTIVE_RESEARCH", name: "Active research" },
  to_stage: { code: "DRAFT_SUBMISSION", name: "Draft submission" },
  actor: { id: "u1", display_name: "Rui Researcher" },
  actor_role: "researcher",
  comment: "Chapters one to three are ready.",
  occurred_at: "2026-09-27T10:00:00Z",
};

function atStart(): Workflow {
  return workflowAt("ACTIVE_RESEARCH", { actions: [startDraft] });
}

function afterStart(): Workflow {
  return workflowAt("DRAFT_SUBMISSION", {
    revision: 1,
    history: [moved, started],
  });
}

async function nextStepPanel() {
  return screen.findByRole("region", { name: "Next step" });
}

describe("ResearchWork page", () => {
  it("shows the current stage, who can see the work and the full history", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": () => json(200, researchWork()),
      "GET /api/v1/research-works/w1/workflow": () => json(200, afterStart()),
    });
    renderAt("/research-works/w1");

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: researchWork().title,
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "You, your research team, your department coordinator and your faculty administrators can see it.",
      ),
    ).toBeInTheDocument();
    const stages = await screen.findByRole("list", { name: "Workflow stages" });
    const current = within(stages)
      .getAllByRole("listitem")
      .find((item) => item.getAttribute("aria-current") === "step");
    expect(current).toHaveTextContent("Draft submission, current stage");
    expect(within(stages).getAllByRole("listitem")[0]).toHaveTextContent(
      "Active research, done",
    );
    const history = screen.getByRole("list", { name: "Workflow history" });
    const [latest, first] = within(history).getAllByRole("listitem");
    expect(latest).toHaveTextContent("Start draft submission");
    expect(latest).toHaveTextContent(
      "Moved to Draft submission · Rui Researcher, Researcher",
    );
    expect(latest).toHaveTextContent("Chapters one to three are ready.");
    expect(first).toHaveTextContent("Workflow started");
    expect(first).toHaveTextContent("Cora Coordinator, Department Coordinator");
    expect(await nextStepPanel()).toHaveTextContent("Waiting for you.");
    expect(screen.getByRole("link", { name: "View proposal" })).toHaveAttribute(
      "href",
      "/proposals/p1",
    );
  });

  it("performs an allowed action with the workflow revision and an idempotency key", async () => {
    const calls = mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": () => json(200, researchWork()),
      "GET /api/v1/research-works/w1/workflow": () => json(200, atStart()),
      "POST /api/v1/research-works/w1/transitions": () =>
        json(201, afterStart()),
    });
    renderAt("/research-works/w1");

    const panel = await nextStepPanel();
    expect(panel).toHaveTextContent("Moves the work to Draft submission.");
    fireEvent.change(within(panel).getByRole("textbox"), {
      target: { value: "Chapters one to three are ready." },
    });
    fireEvent.click(
      within(panel).getByRole("button", { name: "Start draft submission" }),
    );

    expect(
      await screen.findByText("Moved to Draft submission", { exact: false }),
    ).toBeInTheDocument();
    const post = calls.find((call) => call.key.startsWith("POST"));
    expect(header(post?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(header(post?.init, "Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      action: "START_DRAFT_SUBMISSION",
      workflow_revision: 0,
      comment: "Chapters one to three are ready.",
    });
    expect(await nextStepPanel()).toHaveTextContent("Waiting for you.");
  });

  it("reuses the idempotency key when retrying after a lost response", async () => {
    const calls = mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": () => json(200, researchWork()),
      "GET /api/v1/research-works/w1/workflow": () => json(200, atStart()),
      "POST /api/v1/research-works/w1/transitions": [
        () => {
          throw new TypeError("Failed to fetch");
        },
        () => json(200, afterStart()),
      ],
    });
    renderAt("/research-works/w1");

    const panel = await nextStepPanel();
    const button = within(panel).getByRole("button", {
      name: "Start draft submission",
    });
    fireEvent.click(button);
    expect(await within(panel).findByRole("alert")).toBeInTheDocument();
    fireEvent.click(
      within(panel).getByRole("button", { name: "Start draft submission" }),
    );

    await screen.findByText("Moved to Draft submission", { exact: false });
    const keys = calls
      .filter((call) => call.key.startsWith("POST"))
      .map((call) => header(call.init, "Idempotency-Key"));
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
  });

  it("requires a comment before requesting corrections and sends nothing without one", async () => {
    const approve: WorkflowAction = {
      code: "APPROVE",
      label: "Approve",
      to_stage: { code: "COMPLETED", name: "Completed" },
      comment_required: false,
    };
    const corrections: WorkflowAction = {
      code: "REQUEST_FACULTY_CORRECTIONS",
      label: "Request corrections",
      to_stage: { code: "CORRECTIONS", name: "Corrections" },
      comment_required: true,
    };
    const calls = mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": () =>
        json(200, researchWork({ audience: "faculty_administrator" })),
      "GET /api/v1/research-works/w1/workflow": () =>
        json(
          200,
          workflowAt("FACULTY_REVIEW", {
            actions: [approve, corrections],
            template: "FACULTY_RESEARCH",
          }),
        ),
    });
    renderAt("/research-works/w1");

    const panel = await nextStepPanel();
    fireEvent.click(
      within(panel).getByRole("radio", { name: "Request corrections" }),
    );
    expect(panel).toHaveTextContent("What needs to change");
    fireEvent.click(
      within(panel).getByRole("button", { name: "Request corrections" }),
    );

    const summary = await screen.findByRole("alert");
    expect(summary).toHaveTextContent(
      "Explain this step in at least 10 characters.",
    );
    expect(document.activeElement).toBe(summary);
    expect(calls.some((call) => call.key.startsWith("POST"))).toBe(false);
  });

  it("reloads the workflow when it changed after the page opened", async () => {
    const calls = mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": () => json(200, researchWork()),
      "GET /api/v1/research-works/w1/workflow": [
        () => json(200, atStart()),
        () => json(200, afterStart()),
      ],
      "POST /api/v1/research-works/w1/transitions": () =>
        problem(
          409,
          "workflow_revision_changed",
          "The workflow changed after you opened it. Check the current stage and try again.",
        ),
    });
    renderAt("/research-works/w1");

    const panel = await nextStepPanel();
    fireEvent.click(
      within(panel).getByRole("button", { name: "Start draft submission" }),
    );

    expect(await nextStepPanel()).toHaveTextContent("Draft submission");
    expect(
      calls.filter((call) => call.key.endsWith("/workflow")).length,
    ).toBeGreaterThanOrEqual(2);
  });

  it.each<[string, WorkflowRole, string]>([
    ["SUPERVISOR_REVIEW", "supervisor", "Awaiting assignment of a supervisor."],
    ["EXAMINER_REVIEW", "examiner", "Awaiting assignment of an examiner."],
  ])(
    "says %s awaits assignment without implying anyone is assigned",
    async (stage, role, title) => {
      mockApi({
        "GET /api/v1/me": researcher,
        "GET /api/v1/research-works/w1": () => json(200, researchWork()),
        "GET /api/v1/research-works/w1/workflow": () =>
          json(
            200,
            workflowAt(stage, {
              template: role === "examiner" ? "MASTERS_THESIS" : "BSC_PROJECT",
            }),
          ),
      });
      renderAt("/research-works/w1");

      const panel = await nextStepPanel();
      expect(panel).toHaveTextContent(title);
      expect(panel).toHaveTextContent(
        "The department coordinator assigns one under People.",
      );
      expect(within(panel).queryByRole("button")).toBeNull();
    },
  );

  it("tells staff they can't review their own work", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": () =>
        json(200, researchWork({ audience: "faculty_administrator" })),
      "GET /api/v1/research-works/w1/workflow": () =>
        json(
          200,
          workflowAt("FACULTY_REVIEW", { template: "FACULTY_RESEARCH" }),
        ),
    });
    renderAt("/research-works/w1");

    expect(await nextStepPanel()).toHaveTextContent(
      "You can't review your own work. Another Faculty Administrator / Dean must take this step.",
    );
  });

  it("shows a finished workflow and completed status", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": () =>
        json(200, researchWork({ status: "archived" })),
      "GET /api/v1/research-works/w1/workflow": () =>
        json(
          200,
          workflowAt("ARCHIVED", {
            template: "FACULTY_RESEARCH",
            work_status: "archived",
          }),
        ),
    });
    renderAt("/research-works/w1");

    expect(await nextStepPanel()).toHaveTextContent(
      "This workflow is complete. It has no further steps.",
    );
    expect(screen.getByText("Archived", { selector: ".badge" })).toBeVisible();
    expect(
      screen.getByText(/Research administrators can also see it/),
    ).toBeInTheDocument();
  });

  it("shows the same notice for missing and hidden work", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": () =>
        problem(404, "not_found", "Resource not found."),
    });
    renderAt("/research-works/w1");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Research work not found.",
    );
  });

  it("shows a retryable error when the workflow can't be loaded", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": () => json(200, researchWork()),
      "GET /api/v1/research-works/w1/workflow": () =>
        problem(503, "service_unavailable", "Try again."),
    });
    renderAt("/research-works/w1");

    expect(
      await screen.findByText("The workflow couldn't be loaded"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
  });
});
