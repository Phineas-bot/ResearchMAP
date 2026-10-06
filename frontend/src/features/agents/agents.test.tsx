import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  header,
  json,
  me,
  mockApi,
  problem,
  renderAt,
  researcherRole,
  role,
  signedOut,
  supervisorRole,
} from "../../test/api";
import { connection, preparedAction, settledAction } from "../../test/agents";
import { leaveFor } from "./leave";

vi.mock("./leave", () => ({ leaveFor: vi.fn() }));

const TOKEN = "rmq_abcdefghijklmnopqrstuvwxyz";
const request = {
  client_name: "Claude Code",
  redirect_target: "http://localhost:33418",
  requested_write: true,
  expires_at: "2026-10-06T12:10:00Z",
};
const coordinator = role(
  "department_coordinator",
  "Department Coordinator",
  "a-coordinate",
);
const asCoordinator = () =>
  json(
    200,
    me({
      active_role: coordinator,
      roles: [coordinator],
      capabilities: ["workspace.department"],
    }),
  );

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.mocked(leaveFor).mockClear();
});

describe("connecting an agent", () => {
  it("shows the request and allows it in the chosen role, read and write", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "POST /api/v1/agent-authorizations/lookup": () => json(200, request),
      "POST /api/v1/agent-authorizations/approve": () =>
        json(200, {
          redirect_to: "http://localhost:33418/callback?code=rmc_x&state=s",
        }),
    });

    renderAt(`/connect-agent#request=${TOKEN}`);

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Connect an agent",
      }),
    ).toBeInTheDocument();
    expect(await screen.findByText("Claude Code")).toBeInTheDocument();
    expect(screen.getByText("http://localhost:33418")).toBeInTheDocument();
    expect(
      screen.getByText(
        /You are responsible for what your agent reads and does/,
      ),
    ).toBeInTheDocument();
    const roleSelect = screen.getByRole("combobox", { name: "Role" });
    expect(roleSelect).toHaveValue(researcherRole.assignment_id);
    fireEvent.change(roleSelect, {
      target: { value: supervisorRole.assignment_id },
    });
    expect(
      screen.getByRole("radio", { name: "Read and write" }),
    ).toHaveAttribute("aria-checked", "true");

    fireEvent.click(screen.getByRole("button", { name: "Allow" }));

    await vi.waitFor(() =>
      expect(leaveFor).toHaveBeenCalledWith(
        "http://localhost:33418/callback?code=rmc_x&state=s",
      ),
    );
    const lookup = calls.find(
      (call) => call.key === "POST /api/v1/agent-authorizations/lookup",
    );
    expect(JSON.parse(String(lookup?.init?.body))).toEqual({ token: TOKEN });
    const approve = calls.find(
      (call) => call.key === "POST /api/v1/agent-authorizations/approve",
    );
    expect(JSON.parse(String(approve?.init?.body))).toEqual({
      token: TOKEN,
      role_assignment_id: supervisorRole.assignment_id,
      allow_write: true,
    });
    expect(header(approve?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Returning you to Claude Code…",
    );
  });

  it("can allow reading only, or deny", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "POST /api/v1/agent-authorizations/lookup": () => json(200, request),
      "POST /api/v1/agent-authorizations/deny": () =>
        json(200, {
          redirect_to: "http://localhost:33418/callback?error=access_denied",
        }),
    });

    renderAt(`/connect-agent#request=${TOKEN}`);
    fireEvent.click(await screen.findByRole("radio", { name: "Read only" }));
    expect(screen.getByRole("radio", { name: "Read only" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    fireEvent.click(screen.getByRole("button", { name: "Deny" }));

    await vi.waitFor(() =>
      expect(leaveFor).toHaveBeenCalledWith(
        "http://localhost:33418/callback?error=access_denied",
      ),
    );
    expect(
      calls.some(
        (call) => call.key === "POST /api/v1/agent-authorizations/approve",
      ),
    ).toBe(false);
  });

  it("explains a request that has expired or was answered", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "POST /api/v1/agent-authorizations/lookup": () =>
        problem(
          404,
          "agent_authorization_not_found",
          "This connection request has expired or was already answered. Start again from your agent.",
        ),
    });

    renderAt(`/connect-agent#request=${TOKEN}`);

    expect(
      await screen.findByRole("heading", {
        name: "This request can't be answered",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Start again from your agent/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Allow" })).toBeNull();
  });

  it("asks for a link with a request in it", async () => {
    mockApi({ "GET /api/v1/me": () => json(200, me()) });

    renderAt("/connect-agent");

    expect(
      await screen.findByRole("heading", { name: "This link isn't complete" }),
    ).toBeInTheDocument();
  });

  it("returns to the consent screen, request included, after signing in", async () => {
    mockApi({
      "GET /api/v1/me": [signedOut, () => json(200, me())],
      "POST /api/v1/auth/sign-in": () => json(200, me()),
      "POST /api/v1/agent-authorizations/lookup": () => json(200, request),
    });

    renderAt(`/connect-agent#request=${TOKEN}`);
    fireEvent.change(await screen.findByLabelText("Email"), {
      target: { value: "rui@researchmap.test" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "correct-horse-battery" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Connect an agent",
      }),
    ).toBeInTheDocument();
    expect(await screen.findByText("Claude Code")).toBeInTheDocument();
  });
});

describe("connected agents", () => {
  it("lists connections and waiting decisions, and disconnects after a confirmation", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/agent-connections": [
        () => json(200, { items: [connection] }),
        () => json(200, { items: [] }),
      ],
      "GET /api/v1/agent-actions": () =>
        json(200, { items: [preparedAction()] }),
      "DELETE /api/v1/agent-connections/connection-1": () => json(204),
    });

    renderAt("/connected-agents");

    const requests = await screen.findByRole("list", {
      name: "Agent requests",
    });
    expect(
      within(requests).getByRole("link", {
        name: "Review: Prepare a decision on a submitted proposal revision.",
      }),
    ).toHaveAttribute("href", "/connected-agents/actions/action-1");
    const connections = screen.getByRole("list", { name: "Connected agents" });
    expect(within(connections).getByText("Read and write")).toBeInTheDocument();
    expect(within(connections).getByText("Active")).toBeInTheDocument();

    fireEvent.click(
      within(connections).getByRole("button", {
        name: "Disconnect Claude Code",
      }),
    );
    const confirm = screen.getByRole("group", {
      name: "Disconnect Claude Code",
    });
    expect(confirm).toHaveTextContent("stops at once");
    fireEvent.click(
      within(confirm).getByRole("button", { name: "Disconnect" }),
    );

    expect(
      await screen.findByRole("heading", { name: "No agents are connected" }),
    ).toBeInTheDocument();
    const removed = calls.find(
      (call) => call.key === "DELETE /api/v1/agent-connections/connection-1",
    );
    expect(header(removed?.init, "X-CSRF-Token")).toBe("csrf-123");
  });

  it("is reachable from the account menu only where agents are accepted", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/agent-connections": () => json(200, { items: [] }),
      "GET /api/v1/agent-actions": () => json(200, { items: [] }),
    });
    renderAt("/notifications");
    fireEvent.keyDown(
      await screen.findByRole("button", { name: "Account: Rui" }),
      { key: "Enter" },
    );
    expect(
      await screen.findByRole("menuitem", { name: "Connected agents" }),
    ).toHaveAttribute("href", "/connected-agents");
    cleanup();

    mockApi({ "GET /api/v1/me": () => json(200, me()) });
    renderAt("/notifications");
    fireEvent.keyDown(
      await screen.findByRole("button", { name: "Account: Rui" }),
      { key: "Enter" },
    );
    await screen.findByRole("menuitem", { name: "Sign out" });
    expect(
      screen.queryByRole("menuitem", { name: "Connected agents" }),
    ).toBeNull();
  });

  it("says when agent access is turned off", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/agent-actions": () =>
        problem(404, "agent_access_disabled", "Agent access is turned off."),
    });

    renderAt("/connected-agents");

    expect(
      await screen.findByRole("heading", {
        name: "Agent access is turned off",
      }),
    ).toBeInTheDocument();
  });
});

describe("a decision an agent prepared", () => {
  it("shows exactly what will run, as whom, and runs it only on confirmation", async () => {
    const calls = mockApi({
      "GET /api/v1/me": asCoordinator,
      "GET /api/v1/agent-actions/action-1": () => json(200, preparedAction()),
      "GET /api/v1/agent-actions": () => json(200, { items: [] }),
      "GET /api/v1/proposal-versions/v2": () =>
        json(200, {
          id: "v2",
          proposal_id: "p1",
          title: "Low-cost sensor networks",
        }),
      "POST /api/v1/agent-actions/action-1/confirm": () =>
        json(200, settledAction({ status: "completed", result_status: 201 })),
    });

    renderAt("/connected-agents/actions/action-1");

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Prepare a decision on a submitted proposal revision.",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("Waiting for you")).toBeInTheDocument();
    expect(
      screen.getByText("You, Rui, as Department Coordinator"),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("link", { name: "Low-cost sensor networks" }),
    ).toHaveAttribute("href", "/review-queue/p1");
    expect(screen.getByText("approve")).toBeInTheDocument();
    expect(screen.getByText("Clear and feasible.")).toBeInTheDocument();
    expect(calls.some((call) => call.key.startsWith("POST"))).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));

    expect(
      await screen.findByText("ResearchMAP carried it out, as you."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
    const confirmed = calls.find(
      (call) => call.key === "POST /api/v1/agent-actions/action-1/confirm",
    );
    expect(header(confirmed?.init, "X-CSRF-Token")).toBe("csrf-123");
  });

  it("shows the API's reason when a confirmed decision didn't go through", async () => {
    mockApi({
      "GET /api/v1/me": asCoordinator,
      "GET /api/v1/agent-actions/action-1": () =>
        json(
          200,
          settledAction({
            status: "failed",
            result_status: 409,
            result: {
              error: {
                code: "conflict",
                message: "This proposal was already decided.",
                details: {},
                request_id: "req-9",
              },
            },
          }),
        ),
      "GET /api/v1/proposal-versions/v2": () =>
        json(200, { id: "v2", proposal_id: "p1", title: "Sensors" }),
    });

    renderAt("/connected-agents/actions/action-1");

    expect(
      await screen.findByText(/This proposal was already decided\./),
    ).toBeInTheDocument();
    expect(screen.getByText("Didn't go through")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
  });

  it("declines, and says that nothing changed", async () => {
    mockApi({
      "GET /api/v1/me": asCoordinator,
      "GET /api/v1/agent-actions/action-1": () =>
        json(
          200,
          preparedAction({
            path: "/api/v1/research-works/w1/transitions",
            values: { action: "APPROVE", workflow_revision: 3 },
          }),
        ),
      "GET /api/v1/agent-actions": () => json(200, { items: [] }),
      "POST /api/v1/agent-actions/action-1/decline": () =>
        json(200, settledAction({ status: "declined" })),
    });

    renderAt("/connected-agents/actions/action-1");

    expect(
      await screen.findByRole("link", { name: "Open the research work" }),
    ).toHaveAttribute("href", "/research-works/w1");
    fireEvent.click(screen.getByRole("button", { name: "Decline" }));
    expect(
      await screen.findByText("You declined it. Nothing was changed."),
    ).toBeInTheDocument();
  });

  it("offers to confirm again after an interruption, and never to decline", async () => {
    const calls = mockApi({
      "GET /api/v1/me": asCoordinator,
      "GET /api/v1/agent-actions/action-1": () =>
        json(
          200,
          settledAction({
            status: "running",
            stalled: true,
            attempts: 1,
            can_confirm: true,
          }),
        ),
      "GET /api/v1/agent-actions": () => json(200, { items: [] }),
      "GET /api/v1/proposal-versions/v2": () =>
        json(200, { id: "v2", proposal_id: "p1", title: "Sensors" }),
      "POST /api/v1/agent-actions/action-1/confirm": () =>
        json(
          200,
          settledAction({
            status: "completed",
            attempts: 2,
            result_status: 200,
          }),
        ),
    });

    renderAt("/connected-agents/actions/action-1");

    expect(await screen.findByText("It was interrupted")).toBeInTheDocument();
    expect(screen.getByText("Interrupted")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Decline" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Confirm again" }));

    expect(
      await screen.findByText("ResearchMAP carried it out, as you."),
    ).toBeInTheDocument();
    expect(
      calls.filter(
        (call) => call.key === "POST /api/v1/agent-actions/action-1/confirm",
      ),
    ).toHaveLength(1);
  });

  it("shows a confirmed action while it runs, and checks again", async () => {
    mockApi({
      "GET /api/v1/me": asCoordinator,
      "GET /api/v1/agent-actions/action-1": [
        () => json(200, settledAction({ status: "running" })),
        () =>
          json(200, settledAction({ status: "completed", result_status: 201 })),
      ],
      "GET /api/v1/proposal-versions/v2": () =>
        json(200, { id: "v2", proposal_id: "p1", title: "Sensors" }),
    });

    renderAt("/connected-agents/actions/action-1");

    expect(
      await screen.findByText("Running", { selector: ".notice__title" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Check again" }));
    expect(
      await screen.findByText("ResearchMAP carried it out, as you."),
    ).toBeInTheDocument();
  });

  it("says when an interrupted action can't be finished", async () => {
    mockApi({
      "GET /api/v1/me": asCoordinator,
      "GET /api/v1/agent-actions/action-1": () =>
        json(200, settledAction({ status: "interrupted", attempts: 1 })),
      "GET /api/v1/proposal-versions/v2": () =>
        json(200, { id: "v2", proposal_id: "p1", title: "Sensors" }),
    });

    renderAt("/connected-agents/actions/action-1");

    expect(
      await screen.findByText(
        /it can't be finished\. It may or may not have taken effect/,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Confirm/ })).toBeNull();
  });
});
