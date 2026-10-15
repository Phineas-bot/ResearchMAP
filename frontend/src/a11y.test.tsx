import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { RoleAssignment } from "./features/identity/api";
import type { ProposalDetail, ProposalSummary } from "./features/proposals/api";
import { connection as agentConnection, preparedAction } from "./test/agents";
import { seriousViolations } from "./test/axe";
import {
  json,
  me,
  mockApi,
  problem,
  readiness,
  renderAt,
  role,
  signedOut,
} from "./test/api";
import {
  assistanceOn,
  assistanceReport,
  claim,
  cleanVersion,
  textReady,
  workWithVersions,
} from "./test/assistance";
import { check, latest, noChecks, report } from "./test/evidence";
import { importBatch, importRecord } from "./test/imports";
import { literature, search } from "./test/literature";
import {
  coResearcher,
  lead,
  researchWork,
  supervisor,
  teamOf,
  workflowAt,
} from "./test/workflows";

const revision = {
  id: "v1",
  proposal_id: "p1",
  version_number: 1,
  title: "Low-cost sensor networks for campus energy demand",
  abstract: "Campus buildings use most of the university's energy.",
  keywords: ["energy demand", "sensor networks"],
  methodology_summary: "Six-week deployment of 40 sensor nodes.",
  created_by: "u1",
  created_at: "2026-09-20T10:00:00Z",
};

const summary: ProposalSummary = {
  id: "p1",
  title: revision.title,
  research_type: "MASTERS_THESIS",
  status: "draft",
  department: { id: "cs", code: "CS", name: "Computer Science" },
  owner: { id: "u1", display_name: "Rui Researcher" },
  submitted_at: null,
  submitted_version_number: null,
  decided_at: null,
  semester: null,
  current_version_number: 2,
  created_at: revision.created_at,
  updated_at: "2026-09-21T10:00:00Z",
};

const detail: ProposalDetail = {
  ...summary,
  research_work: null,
  current_revision: {
    ...revision,
    id: "v2",
    version_number: 2,
    created_at: summary.updated_at,
  },
  revisions: [
    {
      id: "v1",
      version_number: 1,
      title: revision.title,
      created_at: revision.created_at,
    },
    {
      id: "v2",
      version_number: 2,
      title: revision.title,
      created_at: summary.updated_at,
    },
  ],
};

const researcher = () => json(200, me());
const page = (items: unknown[]) =>
  json(200, { items, page: 1, page_size: 100, total: items.length });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("accessibility of the restyled screens", () => {
  it("reports the violations it is meant to catch", async () => {
    render(
      <main>
        <h1>Check</h1>
        <button type="button" />
        <input type="text" />
      </main>,
    );
    const violations = await seriousViolations();
    expect(violations.some((line) => line.startsWith("button-name"))).toBe(
      true,
    );
    expect(violations.some((line) => line.startsWith("label"))).toBe(true);
  });

  it("authorized Discover results and degraded state", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-search": () =>
        json(200, {
          query: "campus energy",
          mode: "KEYWORD_ONLY",
          index_state: "STALE",
          degraded_reason: "visible_index_incomplete",
          configuration_version: "hybrid-research-search-v1",
          model: null,
          visibility: "AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY",
          total: 1,
          research_type_facets: [
            { value: "BSC_PROJECT", label: "BSc project", count: 1 },
          ],
          department_facets: [
            { value: "cs", label: "Computer Science", count: 1 },
          ],
          items: [
            {
              research_work_id: "w1",
              submission_version_id: "v1",
              title: "Campus energy sensing",
              abstract: "An authorized abstract.",
              keywords: ["energy"],
              research_type: "BSC_PROJECT",
              status: "active",
              department_id: "cs",
              department_name: "Computer Science",
              submitted_at: "2026-09-30T10:00:00Z",
              score: 0.5,
              keyword_score: 0.5,
              semantic_similarity: null,
              matched_fields: ["title"],
              snippet: "An authorized abstract.",
              research_work_url: "/research-works/w1",
            },
          ],
          next_cursor: null,
        }),
      "GET /api/v1/research-works/w1/related": () =>
        json(200, {
          root_work_id: "w1",
          visibility: "AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY",
          total: 0,
          items: [],
        }),
      "GET /api/v1/research-works/w1/lineage": () =>
        json(200, {
          root_work_id: "w1",
          visibility: "AUTHORIZED_INSTITUTIONAL_RESEARCH_ONLY",
          total: 0,
          nodes: [],
          edges: [],
          areas: [],
        }),
    });
    renderAt("/discover?q=campus%20energy");
    await screen.findByRole("link", { name: "Campus energy sensing" });
    expect(await seriousViolations()).toEqual([]);
    fireEvent.click(
      screen.getByRole("button", { name: "Explore relationships" }),
    );
    await screen.findByRole("heading", { name: "Lineage" });
    expect(await seriousViolations()).toEqual([]);
  });

  it("sign-in, before and after a failed submit", async () => {
    mockApi({ "GET /api/v1/me": signedOut });
    renderAt("/sign-in");

    await screen.findByRole("heading", { name: "Sign in" });
    expect(await seriousViolations()).toEqual([]);

    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByText("Enter your email address.");
    expect(await seriousViolations()).toEqual([]);
  });

  it("university-email sign-in and the first-time welcome", async () => {
    mockApi({
      "GET /api/v1/me": signedOut,
      "GET /api/v1/auth/sign-in-options": () =>
        json(200, {
          email_code_enabled: true,
          email_code_domains: ["ictuniversity.edu.cm"],
        }),
      "POST /api/v1/auth/email-code/sign-in": () =>
        json(409, {
          error: {
            code: "enrollment_required",
            message: "Choose your department to finish creating your account.",
            details: {
              departments: [
                {
                  id: "d1",
                  name: "Computer Science",
                  faculty_name: "Faculty of Science",
                },
              ],
            },
            request_id: "req-1",
          },
        }),
    });
    renderAt("/sign-in");

    await screen.findByLabelText("Personal code");
    expect(await seriousViolations()).toEqual([]);

    fireEvent.change(screen.getByLabelText("University email"), {
      target: { value: "jane.doe@ictuniversity.edu.cm" },
    });
    fireEvent.change(screen.getByLabelText("Personal code"), {
      target: { value: "K7QM-4XPA-9TRC" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByRole("heading", { name: "Welcome to ResearchMAP" });
    expect(await seriousViolations()).toEqual([]);
  });

  it("forgot password and choosing a new password from a link (RM-104)", async () => {
    mockApi({
      "GET /api/v1/me": signedOut,
      "POST /api/v1/auth/password-reset-requests": () =>
        json(202, { status: "accepted" }),
    });
    renderAt("/forgot-password");

    await screen.findByRole("heading", { name: "Reset your password" });
    expect(await seriousViolations()).toEqual([]);
    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "rui@researchmap.test" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Email me a reset link" }),
    );
    await screen.findByText("Check your email");
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    window.history.replaceState(null, "", "/reset-password#token=abc123token");
    mockApi({ "GET /api/v1/me": signedOut });
    renderAt("/reset-password");
    await screen.findByLabelText("New password");
    fireEvent.click(screen.getByRole("button", { name: "Save password" }));
    await screen.findByText("Enter your new password again.");
    expect(await seriousViolations()).toEqual([]);
    window.history.replaceState(null, "", "/");
  });

  it("forced password change", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me({ password_change_required: true })),
    });
    renderAt("/workspace");

    await screen.findByRole("heading", { name: "Choose a new password" });
    expect(await seriousViolations()).toEqual([]);
  });

  it("researcher dashboard", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals": () =>
        page([summary, { ...summary, id: "p2", title: "Edge models" }]),
      "GET /api/v1/system/readiness": readiness,
    });
    renderAt("/workspace");

    await screen.findByRole("heading", { name: "Your next step" });
    expect(await seriousViolations()).toEqual([]);
  });

  it("dashboard for a role without the research workspace", async () => {
    const coordinator: RoleAssignment = role(
      "department_coordinator",
      "Department Coordinator",
      "a-coordinate",
    );
    mockApi({
      "GET /api/v1/me": () =>
        json(
          200,
          me({
            active_role: coordinator,
            roles: [coordinator],
            capabilities: ["workspace.department", "users.read_scoped"],
          }),
        ),
      "GET /api/v1/system/readiness": readiness,
    });
    renderAt("/workspace");

    await screen.findByRole("heading", { name: "Your workspace" });
    expect(await seriousViolations()).toEqual([]);
  });

  it("proposal list with data, filters and the visibility policy", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals": () => page([summary]),
    });
    renderAt("/proposals");

    await screen.findByRole("link", { name: summary.title });
    expect(await seriousViolations()).toEqual([]);
  });

  it("proposal list when empty and when loading fails", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals": [
        () => page([]),
        () => problem(503, "service_unavailable", "Service unavailable."),
      ],
    });
    renderAt("/proposals");
    await screen.findByRole("heading", { name: "You have no proposals yet" });
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/proposals");
    await screen.findByRole("alert");
    expect(await seriousViolations()).toEqual([]);
  });

  it("new proposal with an error summary", async () => {
    mockApi({ "GET /api/v1/me": researcher });
    renderAt("/proposals/new");

    fireEvent.click(
      await screen.findByRole("button", { name: "Create draft" }),
    );
    await screen.findByText("Enter a title.");
    expect(await seriousViolations()).toEqual([]);
  });

  it("proposal detail, full history and revision editor", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "GET /api/v1/proposal-analyses": noChecks,
    });
    renderAt("/proposals/p1");
    fireEvent.click(
      await screen.findByRole("button", { name: "Show full history" }),
    );
    await screen.findByRole("tabpanel", { name: "Full history" });
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/proposals/p1/edit");
    await screen.findByRole("button", { name: "Save as revision 3" });
    expect(await seriousViolations()).toEqual([]);
  });

  it("related-work check states and the Evidence tab", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "GET /api/v1/proposal-analyses": [
        latest("p1", null),
        latest(
          "p1",
          check({
            state: "failed",
            completed_at: null,
            provenance: null,
            failure_reference: "7f3a91c2",
          }),
        ),
        latest("p1", check()),
      ],
      "GET /api/v1/proposal-versions/v2/analysis": () => json(200, report()),
    });
    renderAt("/proposals/p1");
    await screen.findByRole("button", { name: "Run on revision 2" });
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/proposals/p1");
    await screen.findByText(/The check couldn't run/);
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/proposals/p1");
    fireEvent.click(await screen.findByRole("button", { name: "View report" }));
    await screen.findByRole("list", { name: "Closest proposals" });
    expect(await seriousViolations()).toEqual([]);
  });

  it("published literature on the Evidence tab, in both themes", async () => {
    for (const theme of ["light", "dark"]) {
      document.documentElement.dataset.theme = theme;
      try {
        mockApi({
          "GET /api/v1/me": researcher,
          "GET /api/v1/proposals/p1": () => json(200, detail),
          "GET /api/v1/proposal-analyses": latest("p1", null),
          "GET /api/v1/proposals/p1/literature": literature(
            search({ version_id: "v1", version_number: 1 }),
          ),
        });
        renderAt("/proposals/p1");
        fireEvent.mouseDown(
          await screen.findByRole("tab", { name: /Evidence/ }),
        );
        await screen.findByRole("list", {
          name: "Published works from OpenAlex",
        });
        await screen.findByRole("region", { name: "About this search" });
        expect(await seriousViolations()).toEqual([]);
        cleanup();

        mockApi({
          "GET /api/v1/me": researcher,
          "GET /api/v1/proposals/p1": () => json(200, detail),
          "GET /api/v1/proposal-analyses": latest("p1", null),
          "GET /api/v1/proposals/p1/literature": literature(null),
        });
        renderAt("/proposals/p1");
        fireEvent.mouseDown(
          await screen.findByRole("tab", { name: /Evidence/ }),
        );
        await screen.findByRole("button", {
          name: "Find published literature",
        });
        expect(await seriousViolations()).toEqual([]);
        cleanup();
      } finally {
        delete document.documentElement.dataset.theme;
      }
    }
  });

  it("earlier revision", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, detail),
      "GET /api/v1/proposal-versions/v1": () => json(200, revision),
    });
    renderAt("/proposals/p1/revisions/v1");

    await screen.findByRole("heading", { name: "Revision 1" });
    expect(await seriousViolations()).toEqual([]);
  });

  it("user administration", async () => {
    const adminRole: RoleAssignment = {
      ...role("system_administrator", "System Administrator", "a-admin"),
      scope: { level: "institution", faculty: null, department: null },
    };
    mockApi({
      "GET /api/v1/me": () =>
        json(
          200,
          me({
            active_role: adminRole,
            roles: [adminRole],
            capabilities: ["identity.administration", "users.read_scoped"],
          }),
        ),
      "GET /api/v1/admin/users": () =>
        page([
          {
            id: "u2",
            email: "amina@researchmap.test",
            display_name: "Amina Okafor",
            status: "active",
            password_change_required: true,
            roles: [role("researcher", "Researcher", "a-research")],
            researcher_profile: null,
          },
        ]),
    });
    renderAt("/admin/users");

    await screen.findByRole("list", { name: "Users" });
    expect(await seriousViolations()).toEqual([]);
  });

  it("phone menu and account menu when open", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals": () => page([summary]),
      "GET /api/v1/system/readiness": readiness,
    });
    renderAt("/workspace");

    fireEvent.click(await screen.findByRole("button", { name: "Open menu" }));
    await screen.findByRole("dialog", { name: "Menu" });
    expect(await seriousViolations()).toEqual([]);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });

    fireEvent.keyDown(screen.getByRole("button", { name: "Account: Rui" }), {
      key: "Enter",
    });
    await screen.findByRole("menu");
    expect(await seriousViolations()).toEqual([]);
  });
  it("the dark theme: account menu with Appearance, and the public header", async () => {
    document.documentElement.dataset.theme = "dark";
    try {
      mockApi({
        "GET /api/v1/me": researcher,
        "GET /api/v1/proposals": () => page([summary]),
        "GET /api/v1/system/readiness": readiness,
      });
      renderAt("/workspace");
      fireEvent.keyDown(
        await screen.findByRole("button", { name: "Account: Rui" }),
        { key: "Enter" },
      );
      await screen.findByRole("menuitemradio", { name: "Dark" });
      expect(await seriousViolations()).toEqual([]);
      cleanup();

      mockApi({
        "GET /api/v1/me": signedOut,
        "GET /api/v1/public/research": () =>
          json(200, { items: [], total: 0, page: 1, page_size: 20 }),
        "GET /api/v1/public/research-areas": () => json(200, { items: [] }),
      });
      renderAt("/public/research");
      expect(
        await screen.findByRole("button", { name: "Appearance: System" }),
      ).toBeInTheDocument();
      expect(await seriousViolations()).toEqual([]);
    } finally {
      delete document.documentElement.dataset.theme;
    }
  });

  it("review-and-submit page, before and after a failed submit", async () => {
    const incomplete: ProposalDetail = {
      ...detail,
      current_revision: { ...detail.current_revision, abstract: "" },
    };
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/proposals/p1": () => json(200, incomplete),
    });
    renderAt("/proposals/p1/submit");

    await screen.findByRole("heading", { name: "What will be sent" });
    expect(await seriousViolations()).toEqual([]);

    fireEvent.click(screen.getByRole("button", { name: /Submit revision/ }));
    await screen.findByRole("alert");
    expect(await seriousViolations()).toEqual([]);
  });

  it("review queue and a submitted proposal, as a coordinator sees them", async () => {
    const coordinatorRole: RoleAssignment = role(
      "department_coordinator",
      "Department Coordinator",
      "a-coordinate",
    );
    const submittedAt = "2026-09-22T09:30:00Z";
    const departmentCheck = check({
      scope: "department",
      origin: "submission",
      requested_by: null,
    });
    mockApi({
      "GET /api/v1/me": () =>
        json(
          200,
          me({
            active_role: coordinatorRole,
            roles: [coordinatorRole],
            capabilities: ["workspace.department", "users.read_scoped"],
          }),
        ),
      "GET /api/v1/proposals": () =>
        page([
          {
            ...summary,
            status: "submitted",
            submitted_at: submittedAt,
            submitted_version_number: 2,
          },
        ]),
      "GET /api/v1/proposals/p1": () =>
        json(200, {
          ...detail,
          status: "submitted",
          submitted_at: submittedAt,
          submitted_version_number: 2,
        }),
      "GET /api/v1/proposal-analyses": latest("p1", departmentCheck),
      "GET /api/v1/proposal-versions/v2/analysis": () =>
        json(200, report({}, departmentCheck)),
    });
    renderAt("/review-queue");
    await screen.findByRole("link", { name: summary.title });
    await screen.findByText("Ready");
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/review-queue/p1");
    await screen.findByText("Submitted revision, read-only.");
    expect(await seriousViolations()).toEqual([]);
    fireEvent.click(await screen.findByRole("button", { name: "View report" }));
    await screen.findByRole("list", { name: "Closest proposals" });
    expect(await seriousViolations()).toEqual([]);
  });

  it("decision panel, recorded decision, researcher feedback and queue tabs", async () => {
    const coordinatorRole: RoleAssignment = role(
      "department_coordinator",
      "Department Coordinator",
      "a-coordinate",
    );
    const asCoordinator = () =>
      json(
        200,
        me({
          active_role: coordinatorRole,
          roles: [coordinatorRole],
          capabilities: ["workspace.department", "users.read_scoped"],
        }),
      );
    const submitted = {
      ...detail,
      status: "submitted",
      submitted_at: "2026-09-22T09:30:00Z",
      submitted_version_number: 2,
    };
    const requested = {
      id: "d1",
      proposal_id: "p1",
      version_id: "v2",
      version_number: 2,
      decision: "request_revision",
      rationale: "Explain how occupancy data will be anonymised.",
      decided_by: { id: "u5", display_name: "Cora Coordinator" },
      decided_by_role: "department_coordinator",
      previous_status: "submitted",
      next_status: "revision_requested",
      policy_version: "v1-implementation-policies@2026-09-21",
      decided_at: "2026-09-23T09:30:00Z",
      semester: null,
      research_work: null,
    };
    mockApi({
      "GET /api/v1/me": [
        asCoordinator,
        asCoordinator,
        asCoordinator,
        researcher,
      ],
      "GET /api/v1/proposals/p1": [
        () => json(200, submitted),
        () => json(200, { ...submitted, status: "revision_requested" }),
      ],
      "GET /api/v1/proposals/p1/decisions": [
        () => json(200, { items: [] }),
        () => json(200, { items: [requested] }),
      ],
      "GET /api/v1/proposals": () =>
        page([
          {
            ...summary,
            status: "revision_requested",
            submitted_version_number: 2,
          },
        ]),
      "GET /api/v1/proposal-analyses": noChecks,
    });
    renderAt("/review-queue/p1");
    const panel = await screen.findByRole("region", { name: "Decision" });
    fireEvent.click(within(panel).getByRole("radio", { name: "Reject" }));
    fireEvent.click(
      within(panel).getByRole("button", { name: "Reject revision 2" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Explain the decision in at least 10 characters.",
    );
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/review-queue/p1");
    await screen.findByText(/Waiting for the researcher to resubmit/);
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/review-queue");
    fireEvent.click(
      await screen.findByRole("radio", { name: /Awaiting resubmission/ }),
    );
    await screen.findByText("Waiting for the researcher");
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/proposals/p1");
    await screen.findByText(/Changes requested on/);
    expect(await seriousViolations()).toEqual([]);
  });

  it("exact-version research review queue and separate evidence panels", async () => {
    const supervisorRole = role("supervisor", "Supervisor", "a-supervisor");
    const asSupervisor = () =>
      json(
        200,
        me({
          active_role: supervisorRole,
          roles: [supervisorRole],
          capabilities: ["workspace.supervision"],
        }),
      );
    const review = {
      id: "00000000-0000-0000-0000-000000000003",
      status: "OPEN",
      research_work: {
        id: "00000000-0000-0000-0000-000000000004",
        title: "Campus energy study",
        research_type: "BSC_PROJECT",
      },
      workflow: {
        instance_id: "00000000-0000-0000-0000-000000000005",
        revision: 2,
        stage: "SUPERVISOR_REVIEW",
        responsible_role: "supervisor",
      },
      source_version: {
        id: "00000000-0000-0000-0000-000000000001",
        submission_id: "00000000-0000-0000-0000-000000000002",
        version_number: 1,
        filename: "draft-report.pdf",
        media_type: "application/pdf",
        size_bytes: 4096,
        sha256: "a".repeat(64),
        submitted_at: "2026-09-30T10:00:00Z",
        file_url: "/api/v1/submission-versions/v1/file",
      },
      can_decide: true,
      created_at: "2026-09-30T10:00:00Z",
    };
    mockApi({
      "GET /api/v1/me": [asSupervisor, asSupervisor],
      "GET /api/v1/submission-reviews": () => json(200, { items: [review] }),
      [`GET /api/v1/submission-reviews/${review.id}`]: () =>
        json(200, {
          ...review,
          evidence: {
            compliance: {
              status: "PENDING",
              reason: null,
              run_id: "00000000-0000-0000-0000-000000000006",
              run_status: "QUEUED",
              standard_version_id: null,
              findings: [],
            },
            similarity: { status: "UNAVAILABLE", reason: "NOT_IMPLEMENTED" },
            ai_risk: { status: "UNAVAILABLE", reason: "NOT_IMPLEMENTED" },
          },
          decisions: [],
          allowed_outcomes: ["APPROVE", "REQUEST_CORRECTIONS", "ESCALATE"],
        }),
      // RM-106: a paraphrase report with a labelled, explained pair.
      [`GET /api/v1/submission-versions/${review.source_version.id}/similarity-reports`]:
        () =>
          json(200, {
            submission_version_id: review.source_version.id,
            advisory: "HUMAN_REVIEW_EVIDENCE_NOT_MISCONDUCT_DECISION",
            items: [
              {
                id: "s2",
                submission_version_id: review.source_version.id,
                processing_run_id: "p1",
                corpus: {
                  id: "c1",
                  definition: "faculty-submitted-active-chunks-v1",
                  digest: "b".repeat(64),
                  exclusions: {},
                  created_at: "2026-10-11T09:00:00Z",
                },
                index_version_id: "i1",
                rerun_of_report_id: null,
                status: "COMPLETE",
                algorithm_version: "submission-paraphrase-v2",
                configuration: {},
                configuration_digest: "c".repeat(64),
                input_digest: "d".repeat(64),
                failure: null,
                queued_at: "2026-10-11T09:00:00Z",
                started_at: "2026-10-11T09:00:10Z",
                completed_at: "2026-10-11T09:00:51Z",
                runtime_ms: 41000,
                matches: [],
                coverage: 0.17,
                coverage_by_label: { verbatim: 0.17, paraphrase: 0 },
                compared_characters: 900,
                stage_timings: { target_pieces: 12 },
                can_rerun: true,
                sources: [
                  {
                    research_work_id: "w2",
                    title: "Occupancy-driven heating control",
                    research_type: "BSC_PROJECT",
                    same_research_work: false,
                    strongest_label: "verbatim",
                    coverage: 0.17,
                    pair_count: 1,
                    pairs: [
                      {
                        ordinal: 1,
                        label: "verbatim",
                        word_overlap: 0.94,
                        cosine: 0.97,
                        confirmation_score: null,
                        entailment_score: null,
                        target_language: "en",
                        source_language: "en",
                        target_text:
                          "Occupancy sensors scheduled heating in halls.",
                        source_text:
                          "Occupancy sensors scheduled the heating in halls.",
                        target_location: {
                          page_number: 3,
                          start_offset: 0,
                          end_offset: 44,
                        },
                        source_location: {
                          page_number: 9,
                          start_offset: 5,
                          end_offset: 54,
                        },
                        source_submission_version_id: "v9",
                        target_file_url: "/api/v1/submission-versions/v1/file",
                        source_file_url: "/api/v1/submission-versions/v9/file",
                        explanation: {
                          status: "COMPLETE",
                          text: "Both passages describe the same heating schedule.",
                          citations: ["a", "b"],
                          unavailable_reason: null,
                          provider: "local",
                          model: "local-model",
                          policy_version: "v1",
                          egress: "institutional",
                          created_at: "2026-10-11T09:01:00Z",
                          advisory: "AI_EXPLANATION_ADVISORY_ONLY",
                        },
                      },
                    ],
                  },
                ],
              },
            ],
          }),
    });

    renderAt("/research-reviews");
    await screen.findByText("draft-report.pdf");
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt(`/research-reviews/${review.id}`);
    await screen.findByRole("region", { name: "AI-risk signals" });
    await screen.findByText(
      "Both passages describe the same heating schedule.",
    );
    expect(await seriousViolations()).toEqual([]);
  });

  it("research work page: actions, errors, assignment wait and finished workflow", async () => {
    const corrections = {
      code: "REQUEST_FACULTY_CORRECTIONS",
      label: "Request corrections",
      to_stage: { code: "CORRECTIONS", name: "Corrections" },
      comment_required: true,
      requires_submission: false,
    };
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": [
        () => json(200, researchWork({ audience: "faculty_administrator" })),
        () => json(200, researchWork()),
        () => json(200, researchWork({ status: "archived" })),
      ],
      "GET /api/v1/research-works/w1/workflow": [
        () =>
          json(
            200,
            workflowAt("FACULTY_REVIEW", {
              template: "FACULTY_RESEARCH",
              actions: [corrections],
            }),
          ),
        () => json(200, workflowAt("SUPERVISOR_REVIEW")),
        () =>
          json(
            200,
            workflowAt("ARCHIVED", {
              template: "FACULTY_RESEARCH",
              work_status: "archived",
            }),
          ),
      ],
    });
    renderAt("/research-works/w1");
    const panel = await screen.findByRole("region", { name: "Next step" });
    fireEvent.click(
      within(panel).getByRole("button", { name: "Request corrections" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Explain this step in at least 10 characters.",
    );
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/research-works/w1");
    await screen.findByText("Awaiting assignment of a supervisor.");
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/research-works/w1");
    await screen.findByText(/This workflow is complete/);
    expect(await seriousViolations()).toEqual([]);
  });

  it("research portfolio, dashboard counts and the People panel with a form open", async () => {
    const coordinatorRole: RoleAssignment = role(
      "department_coordinator",
      "Department Coordinator",
      "a-coordinate",
    );
    const asCoordinator = () =>
      json(
        200,
        me({
          active_role: coordinatorRole,
          roles: [coordinatorRole],
          capabilities: ["workspace.department", "users.read_scoped"],
        }),
      );
    const byType = (bsc: number) => ({
      BSC_PROJECT: bsc,
      MASTERS_THESIS: 0,
      FACULTY_RESEARCH: 0,
    });
    const views = [
      {
        key: "department",
        label: "Department research works",
        count: 1,
        by_research_type: byType(1),
      },
      {
        key: "waiting",
        label: "Waiting for you",
        count: 0,
        by_research_type: byType(0),
      },
      {
        key: "unassigned",
        label: "Missing a supervisor or examiner",
        count: 1,
        by_research_type: byType(1),
      },
    ];
    mockApi({
      "GET /api/v1/me": asCoordinator,
      "GET /api/v1/system/readiness": readiness,
      "GET /api/v1/research-works/summary": () => json(200, { views }),
      "GET /api/v1/research-works": () =>
        json(200, {
          view: "department",
          items: [
            {
              id: "w1",
              title: "Low-cost sensor networks for campus energy demand",
              research_type: "BSC_PROJECT",
              status: "active",
              owner: { id: "u1", display_name: "Rui Researcher" },
              current_stage: {
                code: "SUPERVISOR_REVIEW",
                name: "Supervisor review",
              },
              waiting_for: {
                responsible: "supervisor",
                awaiting_assignment: true,
              },
              supervisor: {
                id: "u7",
                display_name: "Sam Supervisor",
                eligible: false,
              },
              examiner: null,
              updated_at: "2026-09-27T10:00:00Z",
            },
          ],
          page: 1,
          page_size: 100,
          total: 1,
        }),
      "GET /api/v1/research-works/w1": () =>
        json(200, researchWork({ audience: "department_coordinator" })),
      "GET /api/v1/research-works/w1/workflow": () =>
        json(200, workflowAt("SUPERVISOR_REVIEW")),
      "GET /api/v1/research-works/w1/team": () =>
        json(
          200,
          teamOf({
            can_manage: true,
            participants: [lead, coResearcher],
            assignments: [{ ...supervisor, eligible: false }],
          }),
        ),
      "GET /api/v1/research-works/w1/candidates": () =>
        json(200, {
          items: [{ id: "u6", display_name: "Sue Supervisor" }],
          page: 1,
          page_size: 20,
          total: 1,
        }),
    });
    renderAt("/research?view=department");
    await screen.findByRole("list", { name: "Department research works" });
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/workspace");
    await screen.findByRole("list", { name: "Research work counts" });
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/research-works/w1");
    const people = await screen.findByRole("region", { name: "People" });
    fireEvent.click(within(people).getByRole("button", { name: "Replace" }));
    await within(people).findByRole("option", { name: "Sue Supervisor" });
    fireEvent.click(
      within(people).getByRole("button", { name: "Replace supervisor" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Choose a person.",
    );
    expect(await seriousViolations()).toEqual([]);
  });

  it("deliverables, GitHub metadata and the add-output form after a failed submit", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": () => json(200, researchWork()),
      "GET /api/v1/research-works/w1/workflow": () =>
        json(200, workflowAt("DRAFT_SUBMISSION")),
      "GET /api/v1/research-works/w1/submissions": () =>
        json(200, {
          prepared: true,
          items: [
            {
              id: "s1",
              research_work_id: "w1",
              requirement: { code: "DRAFT_REPORT", label: "Draft report" },
              stage: { code: "DRAFT_SUBMISSION", name: "Draft submission" },
              state: "MISSING",
              submitted_at: null,
              corrections_from: null,
              is_next: true,
              can_upload: true,
              submitted_version_id: null,
              submittable_version_id: null,
              versions: [
                {
                  id: "v2",
                  submission_id: "s1",
                  version_number: 2,
                  original_filename: "Draft report.pdf",
                  media_type: "application/pdf",
                  size_bytes: 4096,
                  sha256: "b".repeat(64),
                  uploaded_by: { id: "u1", display_name: "Rui Researcher" },
                  uploaded_at: "2026-09-28T10:00:00Z",
                  scan_status: "PENDING_SCAN",
                  scan_unavailable: true,
                  submitted: false,
                  can_download: false,
                },
                {
                  id: "v1",
                  submission_id: "s1",
                  version_number: 1,
                  original_filename: "Draft report (old).pdf",
                  media_type: "application/pdf",
                  size_bytes: 2048,
                  sha256: "a".repeat(64),
                  uploaded_by: { id: "u1", display_name: "Rui Researcher" },
                  uploaded_at: "2026-09-27T10:00:00Z",
                  scan_status: "CLEAN",
                  scan_unavailable: false,
                  submitted: false,
                  can_download: true,
                },
              ],
            },
          ],
          upload_policy: {
            max_bytes: 52428800,
            allowed_types: ["pdf", "docx"],
          },
        }),
      "GET /api/v1/research-works/w1/outputs": () =>
        json(200, {
          items: [
            {
              id: "o1",
              research_work_id: "w1",
              output_type: "SOFTWARE",
              title: "Occupancy sensor firmware",
              description: null,
              created_by: { id: "u1", display_name: "Rui Researcher" },
              created_at: "2026-09-28T10:00:00Z",
            },
          ],
          allowed_types: ["ARTICLE", "SOFTWARE", "DATASET"],
          can_create: true,
        }),
      "GET /api/v1/research-outputs/o1/repository-link": () =>
        json(200, {
          research_output_id: "o1",
          can_manage: true,
          link: {
            id: "g1",
            research_output_id: "o1",
            provider: "github",
            repository_url: "https://github.com/researchmap/sensor-firmware",
            repository_owner: "researchmap",
            repository_name: "sensor-firmware",
            linked_at: "2026-09-28T08:00:00Z",
            can_manage: true,
            sync: {
              status: "unavailable",
              provider: "github",
              adapter_version: "github-rest-v1",
              last_attempt_at: "2026-09-29T10:00:00Z",
              last_success_at: "2026-09-28T08:30:00Z",
              last_error_code: "provider_unavailable",
              retry_at: null,
            },
            metadata: {
              repository_id: "984321",
              url: "https://github.com/researchmap/sensor-firmware",
              owner: "researchmap",
              name: "sensor-firmware",
              description: "Firmware for campus occupancy sensors.",
              default_branch: "main",
              primary_language: "Rust",
              license_spdx: "MIT",
              visibility: "public",
              archived: false,
              provider_updated_at: "2026-09-28T08:30:00Z",
            },
          },
        }),
    });
    renderAt("/research-works/w1");
    const outputs = await screen.findByRole("region", { name: "Outputs" });
    await screen.findByRole("list", { name: "Required submissions" });
    fireEvent.click(
      await within(outputs).findByRole("button", { name: "Add output" }),
    );
    fireEvent.click(
      within(outputs).getByRole("button", { name: "Add output" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Enter a title.",
    );
    await screen.findByRole("link", { name: "researchmap/sensor-firmware" });
    expect(await seriousViolations()).toEqual([]);
  });

  it("the upload form after a failed submit, beside the version list", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": () => json(200, researchWork()),
      "GET /api/v1/research-works/w1/workflow": () =>
        json(200, workflowAt("DRAFT_SUBMISSION")),
      "GET /api/v1/research-works/w1/submissions": () =>
        json(200, {
          prepared: true,
          items: [
            {
              id: "s1",
              research_work_id: "w1",
              requirement: { code: "DRAFT_REPORT", label: "Draft report" },
              stage: { code: "DRAFT_SUBMISSION", name: "Draft submission" },
              state: "READY",
              submitted_at: null,
              corrections_from: null,
              is_next: true,
              can_upload: true,
              submitted_version_id: null,
              submittable_version_id: "v1",
              versions: [
                {
                  id: "v1",
                  submission_id: "s1",
                  version_number: 1,
                  original_filename: "Draft report.pdf",
                  media_type: "application/pdf",
                  size_bytes: 2048,
                  sha256: "a".repeat(64),
                  uploaded_by: { id: "u1", display_name: "Rui Researcher" },
                  uploaded_at: "2026-09-27T10:00:00Z",
                  scan_status: "CLEAN",
                  scan_unavailable: false,
                  submitted: false,
                  can_download: true,
                },
              ],
            },
          ],
          upload_policy: {
            max_bytes: 52428800,
            allowed_types: ["pdf", "docx"],
          },
        }),
    });
    renderAt("/research-works/w1");
    const deliverables = await screen.findByRole("region", {
      name: "Deliverables",
    });
    fireEvent.click(
      await within(deliverables).findByRole("button", { name: "Upload file" }),
    );
    fireEvent.click(
      within(deliverables).getByRole("button", { name: "Upload version" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Choose a file to upload.",
    );
    expect(await seriousViolations()).toEqual([]);
  });

  it("document metadata with suggestions, history and a failed decision", async () => {
    const source = {
      submission_version_id: "v2",
      version_number: 2,
      processing_run_id: "r1",
      page_number: 1,
      start_offset: 0,
      end_offset: 33,
    };
    const base = {
      extractor: { name: "heuristic-metadata", version: "1" },
      created_at: "2026-09-29T10:00:00Z",
      submitted: true,
      decision: null,
      superseded_by: null,
      superseded_at: null,
    };
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": () => json(200, researchWork()),
      "GET /api/v1/research-works/w1/workflow": () =>
        json(200, workflowAt("SUPERVISOR_REVIEW")),
      "GET /api/v1/research-works/w1/metadata": () =>
        json(200, {
          research_work_id: "w1",
          registered_title: "Campus energy study",
          can_validate: true,
          submissions: [
            {
              submission_id: "s1",
              requirement: { code: "DRAFT_REPORT", label: "Draft report" },
              validated_document_title: null,
              validated_abstract: null,
              validated_keywords: null,
              history: [],
              candidates: [
                {
                  ...base,
                  id: "c1",
                  field: "KEYWORDS",
                  outcome: "FOUND",
                  confidence: "LABELED",
                  extracted_value: "energy demand; sensors",
                  normalized_keywords: ["energy demand", "sensors"],
                  source,
                  status: "PENDING",
                  can_decide: true,
                },
                {
                  ...base,
                  id: "c0",
                  field: "TITLE",
                  outcome: "FOUND",
                  confidence: "POSITIONAL",
                  extracted_value: "An earlier title",
                  normalized_keywords: null,
                  source: { ...source, version_number: 1 },
                  status: "SUPERSEDED",
                  can_decide: false,
                  superseded_by: "c2",
                  superseded_at: "2026-09-29T11:00:00Z",
                },
              ],
            },
          ],
        }),
    });
    renderAt("/research-works/w1");
    const found = await screen.findByRole("region", {
      name: "Document metadata",
    });
    const panel = await within(found).findByRole("region", {
      name: "Suggested keywords",
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Validate" }));
    fireEvent.click(within(panel).getByRole("radio", { name: "Reject" }));
    fireEvent.click(
      within(panel).getByRole("button", { name: "Reject suggestion" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Explain the rejection",
    );
    expect(await seriousViolations()).toEqual([]);
  });
  it("compliance evidence on a version and the standards editor after a failed submit", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "GET /api/v1/research-works/w1": () => json(200, researchWork()),
      "GET /api/v1/research-works/w1/workflow": () =>
        json(200, workflowAt("SUPERVISOR_REVIEW")),
      "GET /api/v1/research-works/w1/submissions": () =>
        json(200, {
          prepared: true,
          items: [
            {
              id: "s1",
              research_work_id: "w1",
              requirement: { code: "DRAFT_REPORT", label: "Draft report" },
              stage: { code: "DRAFT_SUBMISSION", name: "Draft submission" },
              state: "SUBMITTED",
              submitted_at: "2026-09-28T10:05:00Z",
              corrections_from: null,
              is_next: false,
              can_upload: false,
              submitted_version_id: "v1",
              submittable_version_id: null,
              versions: [
                {
                  id: "v1",
                  submission_id: "s1",
                  version_number: 1,
                  original_filename: "Draft report.pdf",
                  media_type: "application/pdf",
                  size_bytes: 1_258_291,
                  sha256: "3f9a1c2e".padEnd(64, "0"),
                  uploaded_by: { id: "u1", display_name: "Rui Researcher" },
                  uploaded_at: "2026-09-28T10:00:00Z",
                  scan_status: "CLEAN",
                  scan_unavailable: false,
                  submitted: true,
                  can_download: true,
                },
              ],
            },
          ],
          upload_policy: { max_bytes: 52428800, allowed_types: ["pdf"] },
        }),
      "GET /api/v1/submission-versions/v1/processing": () =>
        json(200, { submission_version_id: "v1", current: null, runs: [] }),
      "GET /api/v1/submission-versions/v1/compliance-reports": () =>
        json(200, {
          submission_version_id: "v1",
          items: [
            {
              id: "run-1",
              submission_version_id: "v1",
              standard_version_id: "std-1",
              retry_of_run_id: null,
              run_kind: "SUBMITTED",
              status: "COMPLETE",
              binding_time: "2026-09-28T10:05:00Z",
              queued_at: "2026-09-28T10:05:01Z",
              completed_at: "2026-09-28T10:05:02Z",
              can_retry: false,
              failure: null,
              findings: [
                {
                  ordinal: 1,
                  rule_id: "required-methodology",
                  rule_type: "REQUIRED_SECTION",
                  title: "Methodology section",
                  severity: "ERROR",
                  outcome: "FAIL",
                  expected_value: { section_title: "Methodology" },
                  actual_value: { matched: false },
                  evidence: { spans: [] },
                  advisory_evidence: true,
                },
              ],
            },
          ],
        }),
    });
    renderAt("/research-works/w1");
    expect(
      await screen.findByRole("region", { name: "Compliance check" }),
    ).toBeVisible();
    expect(await seriousViolations()).toEqual([]);
    cleanup();
    vi.unstubAllGlobals();

    const dean: RoleAssignment = {
      assignment_id: "a-dean",
      role_code: "faculty_administrator",
      role_name: "Faculty Administrator / Dean",
      scope: {
        level: "faculty",
        faculty: { id: "sci", code: "SCI", name: "Faculty of Science" },
        department: null,
      },
      starts_at: "2026-09-01T00:00:00Z",
      ends_at: null,
    };
    mockApi({
      "GET /api/v1/me": () =>
        json(
          200,
          me({
            active_role: dean,
            roles: [dean],
            capabilities: ["workspace.faculty", "users.read_scoped"],
          }),
        ),
      "GET /api/v1/standard-profiles": () => json(200, { items: [] }),
    });
    renderAt("/standards");
    fireEvent.click(
      await screen.findByRole("button", { name: "New standard" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Create draft" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("3 problems");
    expect(await seriousViolations()).toEqual([]);
  });

  it("collaboration requests with one open, and a new request after a failed submit", async () => {
    const daniel = { id: "u2", display_name: "Daniel Mensah" };
    const request = {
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
      recipient: { id: "u1", display_name: "Rui" },
      revision: {
        number: 1,
        summary: "Continue your research as my final-year project",
        plan: "Add real-time arrival announcements and test them with riders.",
        asks_for: "Your survey questions and interview guide",
        created_at: "2026-09-30T10:00:00Z",
      },
      clarification_rounds: 0,
      max_clarification_rounds: 2,
      created_at: "2026-09-30T10:00:00Z",
      updated_at: "2026-09-30T10:00:00Z",
      history: [
        {
          sequence: 1,
          action: "REQUESTED",
          from_status: null,
          to_status: "PENDING",
          revision_number: 1,
          note: null,
          actor: daniel,
          occurred_at: "2026-09-30T10:00:00Z",
        },
      ],
      can_decide: true,
      can_request_clarification: true,
      can_withdraw: false,
      can_revise: false,
    };
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/collaboration-requests": () =>
        json(200, {
          box: "all",
          counts: { all: 1, received: 1, sent: 0, needs_decision: 1 },
          items: [{ ...request, history: [] }],
          next_cursor: null,
        }),
      "GET /api/v1/collaboration-requests/r1": () => json(200, request),
    });
    renderAt("/collaboration");
    const panel = await screen.findByRole("region", {
      name: "Continue: Accessible bus timetables for low-vision riders",
    });
    fireEvent.click(
      within(panel).getByRole("button", { name: "Ask for clarification" }),
    );
    expect(await within(panel).findByRole("alert")).toBeVisible();
    expect(await seriousViolations()).toEqual([]);
    cleanup();
    vi.unstubAllGlobals();

    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/collaboration/eligible-works": () =>
        json(200, {
          items: [
            {
              research_work_id: "w3",
              title: "Low-power LoRa sensor mesh for smart buildings",
              research_type: "BSC_PROJECT",
              status: "active",
              kind: "CONTRIBUTION",
              registered_year: 2026,
              lead: { id: "u3", display_name: "Kofi Boateng" },
              outputs: [],
            },
          ],
          next_cursor: null,
        }),
    });
    renderAt("/collaboration/new?work=w3");
    const form = await screen.findByRole("region", {
      name: "Contribute: Low-power LoRa sensor mesh for smart buildings",
    });
    fireEvent.click(within(form).getByRole("button", { name: "Send request" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent(
      "3 problems",
    );
    expect(await seriousViolations()).toEqual([]);
  });

  it("publication review queue and decision form", async () => {
    const facultyRole: RoleAssignment = {
      ...role(
        "faculty_administrator",
        "Faculty Administrator / Dean",
        "a-publication",
      ),
      scope: {
        level: "faculty",
        faculty: { id: "sci", code: "SCI", name: "Faculty of Science" },
        department: null,
      },
    };
    const asFaculty = () =>
      json(
        200,
        me({
          active_role: facultyRole,
          roles: [facultyRole],
          capabilities: ["workspace.faculty", "users.read_scoped"],
        }),
      );
    const request = {
      id: "publication-1",
      state: "PENDING",
      output: {
        id: "output-1",
        title: "Campus occupancy dataset",
        output_type: "DATASET",
      },
      research_work: {
        id: "work-1",
        research_type: "BSC_PROJECT",
        faculty: "Faculty of Science",
        department: "Computer Science",
      },
      requested_by: { id: "u1", display_name: "Rui Researcher" },
      requested_at: "2026-10-01T10:00:00Z",
      metadata_fields: ["TITLE", "PUBLIC_SUMMARY"],
      public_summary: "An approved public summary.",
      rights_basis:
        "The research team owns this dataset and permits institutional release.",
      eligibility: {
        eligible: true,
        work_status: "completed",
        reason: "ELIGIBLE_COMPLETED_OR_ARCHIVED",
      },
      file_intent: {
        full_text_permission: false,
        source_submission_version: null,
      },
      embargo: { scope: "NONE", until: null },
      decision: null,
      publication_record: null,
      authors: [{ id: "u1", display_name: "Rui Researcher" }],
      research_areas: [],
    };
    mockApi({
      "GET /api/v1/me": [asFaculty, asFaculty],
      "GET /api/v1/publication-requests": () => json(200, { items: [request] }),
      "GET /api/v1/publication-requests/publication-1": () =>
        json(200, request),
    });

    renderAt("/publication-requests");
    await screen.findByRole("list", { name: "Publication requests" });
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/publication-requests/publication-1");
    const decision = await screen.findByRole("region", { name: "Decision" });
    fireEvent.click(
      within(decision).getByRole("button", { name: "Approve publication" }),
    );
    expect(await within(decision).findByRole("alert")).toHaveTextContent(
      "Explain the decision in at least 10 characters.",
    );
    expect(await seriousViolations()).toEqual([]);
  });

  it("public research search, record page and unavailable record, signed out", async () => {
    const record = {
      identifier: "RM-0123456789ABCDEF0123456789ABCDEF",
      title: "Campus occupancy dataset",
      public_summary: "An approved public summary.",
      research_type: "BSC_PROJECT",
      output_type: "DATASET",
      faculty: "Faculty of Science",
      department: "Computer Science",
      authors: ["Rui Researcher"],
      research_areas: ["Building energy"],
      published_on: "2026-10-01",
      full_text: {
        available: true,
        media_type: "application/pdf",
        available_from: null,
      },
    };
    mockApi({
      "GET /api/v1/public/research": () =>
        json(200, { items: [record], total: 1, page: 1, page_size: 20 }),
      "GET /api/v1/public/research-areas": () =>
        json(200, { items: [{ name: "Building energy", count: 1 }] }),
      [`GET /api/v1/public/research/${record.identifier}`]: () =>
        json(200, record),
      "GET /api/v1/public/research/RM-UNKNOWN": () =>
        problem(404, "not_found", "Resource not found."),
    });

    renderAt("/public/research");
    await screen.findByRole("list", { name: "Published research" });
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt(`/public/research/${record.identifier}`);
    await screen.findByRole("link", { name: "Download full text (PDF)" });
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/public/research/RM-UNKNOWN");
    await screen.findByText("This research isn't publicly available");
    expect(await seriousViolations()).toEqual([]);
  });

  it("AI assistance on a version: cited, unsupported, failed and out of date", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      ...workWithVersions([cleanVersion()]),
      "GET /api/v1/submission-versions/v1/processing": () =>
        json(200, textReady("v1")),
      "GET /api/v1/ai-assistance/status": assistanceOn,
      "GET /api/v1/submission-versions/v1/ai-assistance": () =>
        json(200, {
          state: "available",
          items: [
            assistanceReport(),
            assistanceReport({
              id: "ai-2",
              task: "METADATA",
              claims: [
                claim({
                  kind: "METADATA",
                  field: "ABSTRACT",
                  support: "UNSUPPORTED",
                  unsupported_reason: "VALUE_NOT_IN_CITED_PASSAGE",
                  evidence: [],
                }),
              ],
              stale: true,
              stale_reasons: ["MODEL_CHANGED"],
            }),
            assistanceReport({
              id: "ai-3",
              status: "UNAVAILABLE",
              unavailable_reason: "timeout",
              claims: [],
            }),
          ],
        }),
    });

    renderAt("/research-works/w1");
    await screen.findByRole("group", { name: "AI assistance for version 1" });
    expect(await seriousViolations()).toEqual([]);
  });

  it("notification centre and governance audit", async () => {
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
          capabilities: ["workspace.department", "users.read_scoped"],
        }),
      );
    const researchAdministrator = role(
      "research_administrator",
      "Research Administrator",
      "a-administer",
    );
    const asResearchAdministrator = () =>
      json(
        200,
        me({
          active_role: researchAdministrator,
          roles: [researchAdministrator],
          capabilities: ["workspace.research_administration"],
        }),
      );
    mockApi({
      "GET /api/v1/me": [asCoordinator, asResearchAdministrator],
      "GET /api/v1/notifications": () =>
        json(200, {
          items: [
            {
              id: "notification-1",
              type: "proposal_submitted",
              title: "Proposal ready for review",
              summary:
                "A submitted proposal in your department is ready for review.",
              action_url: "/review-queue/p1",
              created_at: "2026-10-02T10:00:00Z",
              read_at: null,
            },
          ],
          page: 1,
          page_size: 50,
          total: 1,
          unread_count: 1,
        }),
      "GET /api/v1/notification-preferences": () =>
        json(200, {
          in_app_enabled: true,
          email_available: false,
          email_enabled: false,
        }),
      "GET /api/v1/audit-records": () =>
        json(200, {
          items: [],
          page: 1,
          page_size: 50,
          total: 0,
        }),
    });

    renderAt("/notifications");
    await screen.findByRole("list", { name: "Notifications" });
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/audit");
    await screen.findByRole("heading", { name: "No audit records found" });
    expect(await seriousViolations()).toEqual([]);
  });

  it("agent consent, connected agents and a prepared decision", async () => {
    mockApi({
      "GET /api/v1/me": researcher,
      "POST /api/v1/agent-authorizations/lookup": () =>
        json(200, {
          client_name: "Claude Code",
          redirect_target: "http://localhost:33418",
          requested_write: true,
          expires_at: "2026-10-06T12:10:00Z",
        }),
      "GET /api/v1/agent-connections": () =>
        json(200, { items: [agentConnection] }),
      "GET /api/v1/agent-actions": () =>
        json(200, { items: [preparedAction()] }),
      "GET /api/v1/agent-actions/action-1": () => json(200, preparedAction()),
      "GET /api/v1/proposal-versions/v2": () =>
        json(200, { id: "v2", proposal_id: "p1", title: revision.title }),
    });

    renderAt("/connect-agent#request=rmq_abcdefghijklmnopqrstuvwxyz");
    await screen.findByRole("button", { name: "Allow" });
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/connected-agents");
    await screen.findByRole("list", { name: "Agent requests" });
    fireEvent.click(
      screen.getByRole("button", { name: "Disconnect Claude Code" }),
    );
    await screen.findByRole("group", { name: "Disconnect Claude Code" });
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/connected-agents/actions/action-1");
    await screen.findByRole("button", { name: "Confirm" });
    expect(await seriousViolations()).toEqual([]);
  });

  it("historical import list and a batch with a blocked record", async () => {
    const administrator = role(
      "research_administrator",
      "Research Administrator",
      "a-ra",
    );
    const blocked = importRecord({
      status: "BLOCKED",
      people: [
        {
          role: "lead",
          name: "Former Student",
          email: "former@alumni.test",
          account: null,
        },
      ],
      issues: [
        {
          code: "PERSON_UNRESOLVED",
          field: "lead",
          subject: "former@alumni.test",
          message: "No active account matches former@alumni.test.",
        },
        {
          code: "EXISTING_TITLE",
          field: "title",
          subject: "title",
          message: "The department already has research with this title.",
        },
      ],
    });
    mockApi({
      "GET /api/v1/me": () =>
        json(
          200,
          me({
            active_role: administrator,
            roles: [administrator],
            capabilities: ["workspace.research_administration"],
          }),
        ),
      "GET /api/v1/import-batches": () => json(200, { items: [importBatch()] }),
      "GET /api/v1/departments": () =>
        json(200, { items: [], page: 1, page_size: 100, total: 0 }),
      "GET /api/v1/import-batches/b1": () =>
        json(200, importBatch({ records: [blocked] })),
    });

    renderAt("/imports");
    await screen.findByRole("list", { name: "Import batches" });
    expect(await seriousViolations()).toEqual([]);
    cleanup();

    renderAt("/imports/b1");
    await screen.findByText(/No active account matches/);
    expect(await seriousViolations()).toEqual([]);
  });

  it("research administration reference data", async () => {
    const curator = role(
      "research_administrator",
      "Research Administrator",
      "a-ra",
    );
    mockApi({
      "GET /api/v1/me": () =>
        json(
          200,
          me({
            active_role: curator,
            roles: [curator],
            capabilities: ["workspace.research_administration"],
          }),
        ),
      "GET /api/v1/faculties": () =>
        page([
          {
            id: "sci",
            code: "SCI",
            name: "Faculty of Science",
            status: "active",
          },
        ]),
      "GET /api/v1/departments": () =>
        page([
          {
            id: "cs",
            code: "CS",
            name: "Computer Science",
            status: "active",
            faculty_id: "sci",
          },
        ]),
      "GET /api/v1/academic-periods": () => page([]),
      "GET /api/v1/admin/taxonomy/research-areas": () =>
        json(200, {
          items: [
            {
              id: "a1",
              code: "BUILDING-ENERGY",
              name: "Building energy",
              active: false,
              created_at: "2026-10-06T10:00:00Z",
              verified_works: 3,
            },
          ],
        }),
    });

    renderAt("/research-administration");
    await screen.findByRole("list", {
      name: "Departments of Faculty of Science",
    });
    expect(await seriousViolations()).toEqual([]);

    fireEvent.mouseDown(screen.getByRole("tab", { name: "Research areas" }));
    await screen.findByRole("list", { name: "Research areas" });
    expect(await seriousViolations()).toEqual([]);
  });

  it("research classification on a research work", async () => {
    const proposedBy = { id: "u1", display_name: "Rui Researcher" };
    const entry = (overrides: Record<string, unknown>) => ({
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
      proposed_by: proposedBy,
      proposed_at: "2026-10-01T09:00:00Z",
      decided_by: null,
      decided_at: null,
      semester: null,
      note: null,
      ...overrides,
    });
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/research-works/w1": () => json(200, researchWork()),
      "GET /api/v1/research-works/w1/workflow": () =>
        json(200, workflowAt("ACTIVE_RESEARCH")),
      "GET /api/v1/research-works/w1/classifications": () =>
        json(200, {
          research_work_id: "w1",
          research_areas: [
            entry({}),
            entry({
              id: "e2",
              term: {
                id: "a2",
                code: "WATER",
                name: "Water quality",
                active: true,
              },
              state: "REJECTED",
              decided_by: { id: "u2", display_name: "Cora Coordinator" },
              decided_at: "2026-10-02T09:00:00Z",
              semester: null,
              note: "Not what the study covers.",
            }),
          ],
          technologies: [],
          can_propose: true,
          can_decide: false,
          options: {
            research_areas: [{ id: "a3", name: "Air quality" }],
            technologies: [{ id: "t1", name: "LoRaWAN" }],
          },
        }),
    });

    renderAt("/research-works/w1");
    await screen.findByRole("list", { name: "Research areas" });
    expect(await seriousViolations()).toEqual([]);

    fireEvent.click(
      within(
        screen.getByRole("form", { name: "Propose a technology" }),
      ).getByRole("button", { name: "Propose" }),
    );
    await screen.findByText("Choose a technology to propose.", {
      selector: "a, li, p, span",
    });
    expect(await seriousViolations()).toEqual([]);
  });

  it("public homepage for a signed-out visitor", async () => {
    const study = (n: number) => ({
      identifier: `RM-${String(n).padStart(32, "0")}`,
      title: `Published study ${n}`,
      public_summary: "An approved summary.",
      research_type: "MASTERS_THESIS",
      output_type: "DATASET",
      faculty: "Faculty of Science",
      department: "Computer Science",
      authors: ["Rui Researcher"],
      research_areas: ["Building energy"],
      published_on: "2026-10-01",
      full_text: { available: n === 1, media_type: null, available_from: null },
    });
    mockApi({
      "GET /api/v1/me": signedOut,
      "GET /api/v1/public/research": () =>
        json(200, {
          items: [1, 2, 3, 4, 5, 6].map(study),
          total: 24,
          page: 1,
          page_size: 6,
        }),
      "GET /api/v1/public/research-areas": () =>
        json(200, {
          items: [
            { name: "Building energy", count: 14 },
            { name: "Networks and IoT", count: 10 },
          ],
        }),
      "GET /api/v1/public/faculties": () =>
        json(200, {
          faculties: [
            {
              name: "Faculty of Science",
              count: 24,
              departments: [{ name: "Computer Science", count: 24 }],
            },
          ],
          other_departments: [{ name: "Public Health", count: 2 }],
        }),
    });

    // RM-114: the hero photos, the changing research area, an open figure list, and
    // the appearance button, in light and then dark.
    vi.stubEnv(
      "VITE_PUBLIC_HERO_PHOTOS",
      JSON.stringify([
        { src: "/institution/lab.jpg", alt: "Students building robots" },
        { src: "/institution/hall.webp", alt: "Graduates in the hall" },
      ]),
    );
    renderAt("/");
    const figures = await screen.findByRole("region", { name: "Key figures" });
    await screen.findByRole("list", { name: "Recently published research" });
    await screen.findByRole("group", { name: "Photos from the university" });
    screen.getByRole("button", { name: "Pause the changing research areas" });
    screen.getByRole("button", { name: "Appearance: System" });
    expect(await seriousViolations()).toEqual([]);

    fireEvent.click(
      within(figures).getByRole("button", { name: "2 research areas" }),
    );
    await screen.findByRole("list", { name: "Research areas" });
    expect(await seriousViolations()).toEqual([]);

    document.documentElement.dataset.theme = "dark";
    try {
      expect(await seriousViolations()).toEqual([]);
    } finally {
      delete document.documentElement.dataset.theme;
      vi.unstubAllEnvs();
    }
  });
});
