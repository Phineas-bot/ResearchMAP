import {
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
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
import {
  assistanceOn,
  assistanceReport,
  claim,
  cleanVersion,
  textReady,
  workWithVersions,
} from "../../test/assistance";
import { researchWork, workflowAt } from "../../test/workflows";
import type {
  ClassificationEntry,
  WorkClassifications,
} from "./classificationApi";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const rui = { id: "u1", display_name: "Rui Researcher" };
const sam = { id: "u3", display_name: "Sam Supervisor" };

function entry(
  overrides: Partial<ClassificationEntry> = {},
): ClassificationEntry {
  return {
    id: "e1",
    kind: "research-areas",
    term: {
      id: "a1",
      code: "BUILDING-ENERGY",
      name: "Building energy",
      active: true,
    },
    state: "UNVERIFIED",
    source_type: "RESEARCHER_PROPOSAL",
    proposed_by: rui,
    proposed_at: "2026-10-01T09:00:00Z",
    decided_by: null,
    decided_at: null,
    note: null,
    ...overrides,
  };
}

function classified(
  overrides: Partial<WorkClassifications> = {},
): WorkClassifications {
  return {
    research_work_id: "w1",
    research_areas: [],
    technologies: [],
    can_propose: false,
    can_decide: false,
    awaiting_supervisor: false,
    options: { research_areas: [], technologies: [] },
    ...overrides,
  };
}

const work = {
  "GET /api/v1/research-works/w1": () => json(200, researchWork()),
  "GET /api/v1/research-works/w1/workflow": () =>
    json(200, workflowAt("ACTIVE_RESEARCH")),
};

async function section() {
  return screen.findByRole("region", { name: "Research classification" });
}

describe("research classification (RM-096, RM-101)", () => {
  it("lets a researcher propose an area and withdraw an undecided one; technologies stay", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me()),
      ...work,
      "GET /api/v1/research-works/w1/classifications": () =>
        json(
          200,
          classified({
            can_propose: true,
            research_areas: [
              entry({
                state: "VERIFIED",
                decided_by: sam,
                decided_at: "2026-10-02T09:00:00Z",
                note: "Fits the abstract",
              }),
              entry({
                id: "e4",
                term: {
                  id: "a2",
                  code: "WATER",
                  name: "Water quality",
                  active: true,
                },
              }),
            ],
            technologies: [
              entry({
                id: "e2",
                kind: "technologies",
                term: {
                  id: "t1",
                  code: "LORAWAN",
                  name: "LoRaWAN",
                  active: true,
                },
                // Verified by its proposal (RM-101).
                state: "VERIFIED",
                decided_by: rui,
                decided_at: "2026-10-01T09:00:00Z",
              }),
            ],
            options: {
              research_areas: [
                { id: "a1", name: "Building energy" },
                { id: "a2", name: "Water quality" },
                { id: "a3", name: "Soil health" },
              ],
              technologies: [
                { id: "t1", name: "LoRaWAN" },
                { id: "t2", name: "Zigbee" },
              ],
            },
          }),
        ),
      "POST /api/v1/research-works/w1/classifications": () =>
        json(
          201,
          entry({
            id: "e3",
            term: {
              id: "a3",
              code: "SOIL",
              name: "Soil health",
              active: true,
            },
          }),
        ),
      "DELETE /api/v1/research-works/w1/classifications/research-areas/e4":
        () => new Response(null, { status: 204 }),
    });
    renderAt("/research-works/w1");

    const region = await section();
    const areas = await within(region).findByRole("region", {
      name: "Research areas",
    });
    expect(areas).toHaveTextContent("Verified research areas");
    expect(
      within(areas).getByRole("list", { name: "Research areas" }),
    ).toHaveTextContent("Building energyVerifiedProposed by Rui Researcher");
    expect(areas).toHaveTextContent("Verified by Sam Supervisor");
    expect(areas).toHaveTextContent("“Fits the abstract”");

    // Terms already on the work aren't offered again.
    const select = within(areas).getByRole("combobox", {
      name: "Propose a research area",
    });
    expect(
      within(select)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["Choose…", "Soil health"]);
    expect(select).toHaveAccessibleDescription(
      /The work's supervisor verifies each proposal./,
    );
    const form = within(areas).getByRole("form", {
      name: "Propose a research area",
    });
    fireEvent.click(within(form).getByRole("button", { name: "Propose" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent(
      "Choose a research area to propose.",
    );
    fireEvent.change(select, { target: { value: "a3" } });
    fireEvent.click(within(form).getByRole("button", { name: "Propose" }));
    await waitFor(() =>
      expect(
        calls.some(
          (call) =>
            call.key === "POST /api/v1/research-works/w1/classifications",
        ),
      ).toBe(true),
    );
    const post = calls.find(
      (call) => call.key === "POST /api/v1/research-works/w1/classifications",
    );
    expect(header(post?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      kind: "research-areas",
      term_id: "a3",
    });

    const technologies = within(region).getByRole("region", {
      name: "Technologies",
    });
    // A technology counts once proposed: nobody decides or withdraws it.
    expect(
      within(technologies).getByRole("list", { name: "Technologies" }),
    ).toHaveTextContent("LoRaWANVerifiedProposed by Rui Researcher");
    expect(technologies).not.toHaveTextContent("Verified by");
    expect(
      within(technologies).queryByRole("button", { name: /^Withdraw/ }),
    ).not.toBeInTheDocument();
    expect(
      within(technologies).getByRole("combobox", {
        name: "Propose a technology",
      }),
    ).toHaveAccessibleDescription(
      /A technology counts as soon as you propose it./,
    );
    // Researchers can't decide; a verified area can't be withdrawn.
    expect(
      within(region).queryByRole("button", { name: /^Decide/ }),
    ).not.toBeInTheDocument();
    expect(
      within(areas).queryByRole("button", { name: "Withdraw Building energy" }),
    ).not.toBeInTheDocument();
    fireEvent.click(
      within(areas).getByRole("button", { name: "Withdraw Water quality" }),
    );
    await waitFor(() =>
      expect(
        calls.some(
          (call) =>
            call.key ===
            "DELETE /api/v1/research-works/w1/classifications/research-areas/e4",
        ),
      ).toBe(true),
    );
  });

  it("fills the choice from a cited AI suggestion without proposing it", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me()),
      ...workWithVersions([cleanVersion()]),
      "GET /api/v1/submission-versions/v1/processing": () =>
        json(200, textReady("v1")),
      "GET /api/v1/ai-assistance/status": assistanceOn,
      "GET /api/v1/submission-versions/v1/ai-assistance": () =>
        json(200, {
          submission_version_id: "v1",
          items: [
            assistanceReport({
              task: "RESEARCH_AREAS",
              claims: [
                claim({
                  kind: "RESEARCH_AREA",
                  research_area: { id: "a2", name: "Water quality" },
                }),
                claim({
                  kind: "RESEARCH_AREA",
                  research_area: { id: "a9", name: "Unsupported area" },
                  support: "UNSUPPORTED",
                  unsupported_reason: "NO_DOCUMENT_EVIDENCE",
                }),
              ],
            }),
          ],
        }),
      "GET /api/v1/research-works/w1/classifications": () =>
        json(
          200,
          classified({
            can_propose: true,
            options: {
              research_areas: [
                { id: "a1", name: "Building energy" },
                { id: "a2", name: "Water quality" },
                { id: "a9", name: "Unsupported area" },
              ],
              technologies: [],
            },
          }),
        ),
    });
    renderAt("/research-works/w1");

    const areas = await within(await section()).findByRole("region", {
      name: "Research areas",
    });
    const use = await within(areas).findByRole("button", {
      name: "Use suggestion: Water quality",
    });
    expect(
      within(areas).queryByRole("button", { name: /Unsupported area/ }),
    ).not.toBeInTheDocument();
    fireEvent.click(use);
    expect(
      within(areas).getByRole("combobox", { name: "Propose a research area" }),
    ).toHaveValue("a2");
    expect(
      calls.some((call) => call.key.startsWith("POST /api/v1/research-works")),
    ).toBe(false);
  });

  it("attaches server validation to the choice and explains refusals", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      ...work,
      "GET /api/v1/research-works/w1/classifications": () =>
        json(
          200,
          classified({
            can_propose: true,
            options: {
              research_areas: [
                { id: "a1", name: "Building energy" },
                { id: "a2", name: "Water quality" },
              ],
              technologies: [],
            },
          }),
        ),
      "POST /api/v1/research-works/w1/classifications": [
        () =>
          json(422, {
            error: {
              code: "validation_failed",
              message: "The request is not valid.",
              details: {
                field_errors: [
                  {
                    field: "body.term_id",
                    message: "Input should be a valid UUID",
                  },
                ],
              },
              request_id: "req-1",
            },
          }),
        () =>
          problem(
            409,
            "classification_rejected",
            "This research area was rejected for this work. Its supervisor can reconsider it.",
          ),
      ],
    });
    renderAt("/research-works/w1");

    const areas = await within(await section()).findByRole("region", {
      name: "Research areas",
    });
    const form = within(areas).getByRole("form", {
      name: "Propose a research area",
    });
    const select = within(form).getByRole("combobox", {
      name: "Propose a research area",
    });
    fireEvent.change(select, { target: { value: "a1" } });
    fireEvent.click(within(form).getByRole("button", { name: "Propose" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent(
      "Input should be a valid UUID",
    );
    expect(select).toHaveAccessibleDescription(/Input should be a valid UUID/);

    fireEvent.change(select, { target: { value: "a2" } });
    fireEvent.click(within(form).getByRole("button", { name: "Propose" }));
    expect(
      await within(form).findByText(
        "This research area was rejected for this work. Its supervisor can reconsider it.",
      ),
    ).toBeInTheDocument();
  });

  it("says research areas wait while no supervisor is assigned", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      ...work,
      "GET /api/v1/research-works/w1/classifications": () =>
        json(
          200,
          classified({
            can_propose: true,
            awaiting_supervisor: true,
            research_areas: [entry()],
          }),
        ),
    });
    renderAt("/research-works/w1");

    const region = await section();
    const areas = await within(region).findByRole("region", {
      name: "Research areas",
    });
    expect(areas).toHaveTextContent(
      "No supervisor is assigned to this work yet, so these proposals wait. The supervisor verifies them once assigned.",
    );
    expect(
      within(region).getByRole("region", { name: "Technologies" }),
    ).not.toHaveTextContent("No supervisor is assigned");
  });

  it("lets the assigned supervisor verify or reject with a note", async () => {
    const supervisor = role("supervisor", "Supervisor", "a-supervise");
    const calls = mockApi({
      "GET /api/v1/me": () =>
        json(200, me({ active_role: supervisor, roles: [supervisor] })),
      ...work,
      "GET /api/v1/research-works/w1/classifications": () =>
        json(200, classified({ can_decide: true, research_areas: [entry()] })),
      "POST /api/v1/research-works/w1/classifications/research-areas/e1/decision":
        () =>
          json(
            200,
            entry({
              state: "REJECTED",
              decided_by: sam,
              decided_at: "2026-10-02T09:00:00Z",
            }),
          ),
    });
    renderAt("/research-works/w1");

    const region = await section();
    expect(
      within(region).queryByRole("form", { name: /^Propose/ }),
    ).not.toBeInTheDocument();
    fireEvent.click(
      await within(region).findByRole("button", {
        name: "Decide Building energy",
      }),
    );
    const form = within(region).getByRole("form", {
      name: "Decide on Building energy",
    });
    fireEvent.click(within(form).getByRole("radio", { name: "Reject" }));
    fireEvent.change(within(form).getByLabelText("Note (optional)"), {
      target: { value: "Not what the study covers." },
    });
    fireEvent.click(within(form).getByRole("button", { name: "Reject" }));

    await waitFor(() =>
      expect(
        calls.some((call) => call.key.endsWith("/research-areas/e1/decision")),
      ).toBe(true),
    );
    const decision = calls.find((call) =>
      call.key.endsWith("/research-areas/e1/decision"),
    );
    expect(JSON.parse(String(decision?.init?.body))).toEqual({
      decision: "REJECT",
      note: "Not what the study covers.",
    });
  });
});
