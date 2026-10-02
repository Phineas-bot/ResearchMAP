import {
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { header, json, me, mockApi, problem, renderAt } from "../../test/api";
import { seriousViolations } from "../../test/axe";
import type {
  CollaborationRequest,
  EligibleWork,
  Inbox,
  RequestTransition,
} from "./api";

const rui = { id: "u1", display_name: "Rui" };
const daniel = { id: "u2", display_name: "Daniel Mensah" };
const kofi = { id: "u3", display_name: "Kofi Boateng" };

const requested: RequestTransition = {
  sequence: 1,
  action: "REQUESTED",
  from_status: null,
  to_status: "PENDING",
  revision_number: 1,
  note: null,
  actor: daniel,
  occurred_at: "2026-09-30T10:00:00Z",
};

const received: CollaborationRequest = {
  id: "r1",
  kind: "CONTINUATION",
  status: "PENDING",
  direction: "RECEIVED",
  visibility: "PARTIES_ONLY",
  research_work_id: "w1",
  work_title: "Accessible bus timetables for low-vision riders",
  research_type: "BSC_PROJECT",
  output: null,
  requester: daniel,
  recipient: rui,
  revision: {
    number: 1,
    summary: "Continue your research as my final-year project",
    plan: "Add real-time arrival announcements and test them with riders.",
    asks_for: "Your survey questions and interview guide",
    created_at: requested.occurred_at,
  },
  clarification_rounds: 0,
  max_clarification_rounds: 2,
  created_at: requested.occurred_at,
  updated_at: requested.occurred_at,
  history: [requested],
  can_decide: true,
  can_request_clarification: true,
  can_withdraw: false,
  can_revise: false,
};

const question: RequestTransition = {
  sequence: 2,
  action: "CLARIFICATION_REQUESTED",
  from_status: "PENDING",
  to_status: "CLARIFICATION_REQUESTED",
  revision_number: 1,
  note: "Which transit feed will you use?",
  actor: kofi,
  occurred_at: "2026-10-01T09:00:00Z",
};

const sent: CollaborationRequest = {
  ...received,
  id: "r2",
  kind: "CONTRIBUTION",
  status: "CLARIFICATION_REQUESTED",
  direction: "SENT",
  research_work_id: "w2",
  work_title: "Privacy-preserving occupancy counting",
  requester: rui,
  recipient: kofi,
  clarification_rounds: 1,
  history: [{ ...requested, actor: rui }, question],
  can_decide: false,
  can_request_clarification: false,
  can_withdraw: true,
  can_revise: true,
};

function inbox(
  items: CollaborationRequest[],
  box: Inbox["box"] = "all",
): Inbox {
  return {
    box,
    counts: {
      all: 2,
      received: 1,
      sent: 1,
      needs_decision: 1,
    },
    items: items.map((item) => ({ ...item, history: [] })),
    next_cursor: null,
  };
}

const eligible: EligibleWork = {
  research_work_id: "w3",
  title: "Low-power LoRa sensor mesh for smart buildings",
  research_type: "BSC_PROJECT",
  status: "completed",
  kind: "CONTINUATION",
  registered_year: 2025,
  lead: kofi,
  outputs: [{ id: "o1", output_type: "SOFTWARE", title: "Mesh firmware" }],
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("collaboration requests", () => {
  it("lists received and sent requests and records the recipient's decision once", async () => {
    const decisions: {
      body: unknown;
      key: string | undefined;
      csrf: string | undefined;
    }[] = [];
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/collaboration-requests": (_init, url) =>
        json(
          200,
          inbox([received, sent], url.searchParams.get("box") as Inbox["box"]),
        ),
      "GET /api/v1/collaboration-requests/r1": [
        () => json(200, received),
        () =>
          json(200, {
            ...received,
            status: "ACCEPTED",
            can_decide: false,
            can_request_clarification: false,
          }),
      ],
      "POST /api/v1/collaboration-requests/r1/decision": [
        (init) => {
          decisions.push({
            body: JSON.parse(String(init?.body)),
            key: header(init, "Idempotency-Key"),
            csrf: header(init, "X-CSRF-Token"),
          });
          return problem(503, "service_unavailable", "Try again shortly.");
        },
        (init) => {
          decisions.push({
            body: JSON.parse(String(init?.body)),
            key: header(init, "Idempotency-Key"),
            csrf: header(init, "X-CSRF-Token"),
          });
          return json(200, {
            ...received,
            status: "ACCEPTED",
            can_decide: false,
            can_request_clarification: false,
          });
        },
      ],
    });

    renderAt("/collaboration");

    const list = await screen.findByRole("list", { name: "Requests" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent(
      "ReceivedDaniel Mensah wants to continue Accessible bus timetables",
    );
    expect(rows[0]).toHaveTextContent("Needs your decision");
    expect(rows[1]).toHaveTextContent(
      "You offered to contribute to Privacy-preserving occupancy counting",
    );
    expect(rows[1]).toHaveTextContent("Clarification requested");
    expect(within(rows[0]).getByRole("link")).toHaveAttribute(
      "aria-current",
      "true",
    );
    expect(screen.getByRole("radio", { name: "Received 1" })).toBeVisible();

    const panel = await screen.findByRole("region", {
      name: "Continue: Accessible bus timetables for low-vision riders",
    });
    expect(
      within(panel).getByText("Your survey questions and interview guide"),
    ).toBeVisible();
    expect(
      within(panel).getByText(
        "Only you and Daniel Mensah can see this request.",
      ),
    ).toBeVisible();
    expect(
      within(panel).getByRole("list", { name: "Request history" }),
    ).toHaveTextContent("Requested by Daniel Mensah");
    expect(
      within(panel).getByRole("list", { name: "Request history" }),
    ).toHaveTextContent("Your decision · pending");

    fireEvent.click(
      within(panel).getByRole("button", { name: "Ask for clarification" }),
    );
    expect(await within(panel).findByRole("alert")).toHaveTextContent(
      "Write the question you want Daniel Mensah to answer.",
    );
    expect(calls.some((call) => call.key.startsWith("POST"))).toBe(false);

    fireEvent.change(within(panel).getByLabelText("Note to Daniel Mensah"), {
      target: { value: "Happy to share the guide." },
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Accept" }));
    expect(await within(panel).findByText("Try again shortly.")).toBeVisible();
    fireEvent.click(within(panel).getByRole("button", { name: "Accept" }));

    await waitFor(() => expect(decisions).toHaveLength(2));
    expect(decisions[0].body).toEqual({
      decision: "ACCEPT",
      revision_number: 1,
      note: "Happy to share the guide.",
    });
    expect(decisions[0].csrf).toBe("csrf-123");
    expect(decisions[0].key).toMatch(/^[0-9a-f-]{36}$/);
    // A retried click reuses the key, so the server records the decision once.
    expect(decisions[1].key).toBe(decisions[0].key);
    await waitFor(() =>
      expect(
        within(panel).queryByRole("button", { name: "Accept" }),
      ).toBeNull(),
    );
  });

  it("shows the requester the question, revision link and withdrawal", async () => {
    let withdrawn = false;
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/collaboration-requests": () =>
        json(200, inbox([sent], "sent")),
      "GET /api/v1/collaboration-requests/r2": () =>
        json(
          200,
          withdrawn
            ? {
                ...sent,
                status: "WITHDRAWN",
                can_withdraw: false,
                can_revise: false,
              }
            : sent,
        ),
      "POST /api/v1/collaboration-requests/r2/withdraw": (init) => {
        expect(header(init, "Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
        withdrawn = true;
        return json(200, {
          ...sent,
          status: "WITHDRAWN",
          can_withdraw: false,
          can_revise: false,
        });
      },
    });

    renderAt("/collaboration?box=sent&request=r2");

    const panel = await screen.findByRole("region", {
      name: "Contribute: Privacy-preserving occupancy counting",
    });
    expect(
      within(panel).getByText("Kofi Boateng asked for clarification"),
    ).toBeVisible();
    // Both the waiting question and the history quote it.
    expect(
      within(panel).getAllByText("Which transit feed will you use?"),
    ).toHaveLength(2);
    expect(
      within(panel).getByRole("link", { name: "Revise request" }),
    ).toHaveAttribute("href", "/collaboration/requests/r2/revise");
    expect(within(panel).queryByRole("button", { name: "Accept" })).toBeNull();

    fireEvent.click(
      within(panel).getByRole("button", { name: "Withdraw request" }),
    );
    await waitFor(() =>
      expect(
        within(panel).queryByRole("button", { name: "Withdraw request" }),
      ).toBeNull(),
    );
    expect(within(panel).getByText("Withdrawn")).toBeVisible();
  });

  it("chooses eligible research and sends a validated request", async () => {
    const sentBodies: unknown[] = [];
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/collaboration/eligible-works": () =>
        json(200, { items: [eligible], next_cursor: null }),
      "POST /api/v1/research-works/w3/collaboration-requests": (init) => {
        sentBodies.push(JSON.parse(String(init?.body)));
        return json(201, { ...received, id: "r9", direction: "SENT" });
      },
      "GET /api/v1/collaboration-requests": () => json(200, inbox([], "sent")),
      "GET /api/v1/collaboration-requests/r9": () =>
        json(200, { ...received, id: "r9", direction: "SENT" }),
    });

    renderAt("/collaboration/new");

    const list = await screen.findByRole("list", {
      name: "Research you can ask about",
    });
    expect(list).toHaveTextContent(
      "Low-power LoRa sensor mesh for smart buildings",
    );
    expect(list).toHaveTextContent("Led by Kofi Boateng");
    fireEvent.click(
      within(list).getByRole("button", {
        name: "Choose: Low-power LoRa sensor mesh for smart buildings",
      }),
    );
    const form = await screen.findByRole("region", {
      name: "Continue: Low-power LoRa sensor mesh for smart buildings",
    });
    expect(
      within(form).getByText(
        "Only you and Kofi Boateng will see this request.",
      ),
    ).toBeVisible();

    fireEvent.click(within(form).getByRole("button", { name: "Send request" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent(
      "Fix 3 problems",
    );
    expect(sentBodies).toEqual([]);

    fireEvent.change(within(form).getByLabelText("About"), {
      target: { value: "o1" },
    });
    fireEvent.change(within(form).getByLabelText("Proposal"), {
      target: { value: "Continue your mesh as my final-year project" },
    });
    fireEvent.change(within(form).getByLabelText("Plan"), {
      target: { value: "Port the firmware to the new campus gateways." },
    });
    fireEvent.change(within(form).getByLabelText("Asks for"), {
      target: { value: "Gateway configuration notes" },
    });
    fireEvent.click(within(form).getByRole("button", { name: "Send request" }));

    await waitFor(() => expect(sentBodies).toHaveLength(1));
    expect(sentBodies[0]).toEqual({
      kind: "CONTINUATION",
      summary: "Continue your mesh as my final-year project",
      plan: "Port the firmware to the new campus gateways.",
      asks_for: "Gateway configuration notes",
      research_output_id: "o1",
    });
    expect(
      await screen.findByRole("heading", { name: "Collaboration" }),
    ).toBeVisible();
  });

  it("explains empty and failed states", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/collaboration-requests": [
        () => problem(500, "internal_error", "Something went wrong."),
        () =>
          json(200, {
            box: "all",
            counts: { all: 0, received: 0, sent: 0, needs_decision: 0 },
            items: [],
            next_cursor: null,
          }),
      ],
    });

    renderAt("/collaboration");

    expect(
      await screen.findByRole("heading", {
        name: "Your requests couldn't be loaded",
      }),
    ).toBeVisible();
    expect(screen.getByText("req-1")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByRole("heading", {
        name: "No collaboration requests yet",
      }),
    ).toBeVisible();
    expect(
      screen.getByRole("link", { name: "Find research to join" }),
    ).toHaveAttribute("href", "/collaboration/new");
    expect(await seriousViolations()).toEqual([]);
  });
});
