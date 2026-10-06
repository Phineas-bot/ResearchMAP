import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { header, json, me, mockApi, renderAt, role } from "../../test/api";
import { researchWork, workflowAt } from "../../test/workflows";
import { importBatch, importRecord } from "../../test/imports";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const administrator = role(
  "research_administrator",
  "Research Administrator",
  "a-ra",
);
const coordinator = role(
  "department_coordinator",
  "Department Coordinator",
  "a-dc",
);
const asAdministrator = me({
  active_role: administrator,
  roles: [administrator],
  capabilities: ["workspace.research_administration"],
});
const asCoordinator = me({
  active_role: coordinator,
  roles: [coordinator],
  capabilities: ["workspace.department"],
});

describe("Historical import list", () => {
  it("lets a research administrator stage a batch and shows manifest problems from the server", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, asAdministrator),
      "GET /api/v1/import-batches": () => json(200, { items: [] }),
      "GET /api/v1/departments": () =>
        json(200, {
          items: [
            {
              id: "cs",
              code: "CS",
              name: "Computer Science",
              status: "active",
              faculty_id: "sci",
            },
          ],
          page: 1,
          page_size: 100,
          total: 1,
        }),
      "POST /api/v1/import-batches": () =>
        json(422, {
          error: {
            code: "import_manifest_invalid",
            message:
              "The manifest is not a valid researchmap-import-v1 document.",
            details: {
              field_errors: [
                {
                  field: "manifest.records.0.title",
                  message: "Field required",
                },
              ],
            },
            request_id: "req-1",
          },
        }),
    });
    renderAt("/imports");

    expect(await screen.findByText("No import batches yet")).toBeVisible();
    expect(
      screen.getByText(/Imported records stay internal/, { selector: "p" }),
    ).toBeVisible();
    fireEvent.click(
      await screen.findByRole("radio", { name: "Manifest (JSON)" }),
    );
    fireEvent.change(await screen.findByLabelText("Department"), {
      target: { value: "cs" },
    });
    fireEvent.change(screen.getByLabelText("Batch name"), {
      target: { value: "2019 BSc archive" },
    });
    const manifest = new File(
      [JSON.stringify({ schema: "researchmap-import-v1", records: [{}] })],
      "manifest.json",
      { type: "application/json" },
    );
    fireEvent.change(screen.getByLabelText("Manifest"), {
      target: { files: [manifest] },
    });
    expect(await screen.findByText(/Manifest ready: 1 record/)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Stage batch" }));

    expect(await screen.findAllByText(/Field required/)).not.toHaveLength(0);
    const post = calls.find(
      (call) => call.key === "POST /api/v1/import-batches",
    );
    expect(header(post?.init, "Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
    expect(JSON.parse(String(post?.init?.body))).toMatchObject({
      department_id: "cs",
      label: "2019 BSc archive",
      manifest: { schema: "researchmap-import-v1" },
    });
  });

  it("shows approvers their department's batches without the staging form", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, asCoordinator),
      "GET /api/v1/import-batches": () => json(200, { items: [importBatch()] }),
    });
    renderAt("/imports");

    const rows = await screen.findByRole("list", { name: "Import batches" });
    expect(
      within(rows).getByRole("link", { name: "2019 BSc archive" }),
    ).toHaveAttribute("href", "/imports/b1");
    expect(within(rows).getByText("Validated")).toBeVisible();
    expect(screen.queryByRole("heading", { name: "Stage a batch" })).toBeNull();
  });
});

describe("Historical import batch", () => {
  it("reconciles a blocked record's person and duplicate, then validates", async () => {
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
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, asAdministrator),
      "GET /api/v1/import-batches/b1": () =>
        json(200, importBatch({ records: [blocked] })),
      "GET /api/v1/import-batches/b1/people": () =>
        json(200, {
          items: [
            {
              id: "u7",
              display_name: "Fiona Former",
              email: "fiona@researchmap.test",
            },
          ],
        }),
      "POST /api/v1/import-records/r1/reconciliations": () =>
        json(201, importBatch({ state: "STAGED", records: [blocked] })),
      "POST /api/v1/import-batches/b1/validation": () =>
        json(200, importBatch({ records: [importRecord()] })),
    });
    renderAt("/imports/b1");

    expect(await screen.findByText(/No active account matches/)).toBeVisible();
    expect(screen.getAllByText("Blocked").length).toBeGreaterThan(0);
    fireEvent.change(
      screen.getByLabelText("Existing account for former@alumni.test"),
      { target: { value: "fio" } },
    );
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Map former@alumni.test to Fiona Former",
      }),
    );
    await vi.waitFor(() =>
      expect(
        calls.filter((call) => call.key.endsWith("/reconciliations")),
      ).toHaveLength(1),
    );
    const mapping = calls.find((call) => call.key.endsWith("/reconciliations"));
    expect(JSON.parse(String(mapping?.init?.body))).toEqual({
      kind: "PERSON",
      subject: "former@alumni.test",
      decision: "MAPPED",
      target_id: "u7",
    });

    fireEvent.click(screen.getByRole("button", { name: "Not a duplicate" }));
    expect(
      await screen.findAllByText("Explain it in at least 10 characters."),
    ).not.toHaveLength(0);

    fireEvent.click(screen.getByRole("button", { name: "Validate batch" }));
    expect(await screen.findAllByText("Valid")).not.toHaveLength(0);
    expect(
      calls.some(
        (call) => call.key === "POST /api/v1/import-batches/b1/validation",
      ),
    ).toBe(true);
  });

  it("lets the approver approve the exact report with a retry-safe key", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, asCoordinator),
      "GET /api/v1/import-batches/b1": () =>
        json(
          200,
          importBatch({
            can: {
              stage: false,
              validation: false,
              decide: true,
              commit: false,
              supersede: false,
            },
          }),
        ),
      "POST /api/v1/import-batches/b1/decisions": () =>
        json(
          201,
          importBatch({
            state: "APPROVED",
            approval: {
              outcome: "APPROVED",
              rationale: "Reconciled pilot batch approved.",
              validation_digest: "c".repeat(64),
              decided_by: { id: "u2", display_name: "Cora Coordinator" },
              decided_as_role: "department_coordinator",
              decided_at: "2026-10-03T10:00:00Z",
            },
            can: {
              stage: false,
              validation: false,
              decide: false,
              commit: false,
              supersede: false,
            },
          }),
        ),
    });
    renderAt("/imports/b1");

    expect(
      await screen.findByRole("heading", { name: "Approval" }),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: "Validate batch" })).toBeNull();
    expect(screen.queryByLabelText("Record file")).toBeNull();
    fireEvent.change(screen.getByLabelText("Rationale"), {
      target: { value: "Reconciled pilot batch approved." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Approve batch" }));

    expect(await screen.findByText(/Approved by/)).toBeVisible();
    const post = calls.find((call) => call.key.endsWith("/decisions"));
    expect(header(post?.init, "Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      outcome: "APPROVED",
      rationale: "Reconciled pilot batch approved.",
    });
  });

  it("shows a committed record's projection progress and its imported work", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, asAdministrator),
      "GET /api/v1/import-batches/b1": () =>
        json(
          200,
          importBatch({
            state: "COMMITTED",
            committed_by: { id: "u9", display_name: "Ari Archivist" },
            committed_at: "2026-10-03T11:00:00Z",
            can: {
              stage: false,
              validation: false,
              decide: false,
              commit: false,
              supersede: true,
            },
            records: [
              importRecord({
                status: "COMMITTED",
                result: {
                  research_work_id: "w1",
                  submission_version_id: "v1",
                  processing: "COMPLETE",
                  search: "QUEUED",
                  graph: "SYNCED",
                },
              }),
            ],
          }),
        ),
    });
    renderAt("/imports/b1");

    expect(
      await screen.findByRole("link", { name: "Open the imported work" }),
    ).toHaveAttribute("href", "/research-works/w1");
    expect(screen.getAllByText("Done")).toHaveLength(2);
    expect(screen.getByText("In progress")).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Mark superseded" }),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: "Commit batch" })).toBeNull();
  });
});

describe("An imported research work", () => {
  it("says it came from a historical import and links no proposal", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/research-works/w1": () =>
        json(
          200,
          researchWork({
            origin: "IMPORT",
            proposal_id: null,
            proposal_version_id: null,
            proposal_version_number: null,
            status: "archived",
          }),
        ),
      "GET /api/v1/research-works/w1/workflow": () =>
        json(200, workflowAt("SUPERVISOR_REVIEW")),
    });
    renderAt("/research-works/w1");

    expect(
      await screen.findByText(
        "Imported from a validated historical batch, without a proposal",
      ),
    ).toBeVisible();
    expect(screen.queryByRole("link", { name: "View proposal" })).toBeNull();
  });
});

const departmentsPage = () =>
  json(200, {
    items: [
      {
        id: "cs",
        code: "CS",
        name: "Computer Science",
        status: "active",
        faculty_id: "sci",
      },
    ],
    page: 1,
    page_size: 100,
    total: 1,
  });

const COLUMNS =
  "source_id,research_type,title,abstract,keywords,academic_year,status,lead_name,lead_email,co_researchers,supervisor_name,supervisor_email,research_areas,file_name";

function sheet(row: string): File {
  return new File([`${COLUMNS}\r\n${row}\r\n`], "archive.csv", {
    type: "text/csv",
  });
}

function fillStaging(sheetFile: File, recordFiles: File[]) {
  fireEvent.change(screen.getByLabelText("Department"), {
    target: { value: "cs" },
  });
  fireEvent.change(screen.getByLabelText("Batch name"), {
    target: { value: "2019 BSc archive" },
  });
  fireEvent.change(screen.getByLabelText("Spreadsheet"), {
    target: { files: [sheetFile] },
  });
  fireEvent.change(screen.getByLabelText("Record files"), {
    target: { files: recordFiles },
  });
}

describe("staging from a spreadsheet (RM-095)", () => {
  it("stages the converted manifest, then uploads each record's file", async () => {
    const pdf = new File(["%PDF-1.7 heating"], "LEGACY-1.pdf", {
      type: "application/pdf",
    });
    const staged = importBatch({
      records: [importRecord({ id: "r1" })],
    });
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, asAdministrator),
      "GET /api/v1/import-batches": () => json(200, { items: [] }),
      "GET /api/v1/departments": departmentsPage,
      "POST /api/v1/import-batches": () => json(201, staged),
      "POST /api/v1/import-records/r1/file": () => json(200, staged),
      "GET /api/v1/import-batches/b1": () => json(200, staged),
    });
    renderAt("/imports");

    expect(
      await screen.findByRole("radio", { name: "Spreadsheet" }),
    ).toHaveAttribute("aria-checked", "true");
    expect(
      screen.getByRole("link", { name: "Download the spreadsheet template" }),
    ).toHaveAttribute("download", "researchmap-import-template.csv");
    await screen.findByRole("option", { name: "Computer Science" });
    fillStaging(
      sheet(
        "LEGACY-1,BSc project,Occupancy-aware heating,,energy demand,2019/2020,archived,Rui Researcher,researcher@researchmap.test,,,,Building energy,LEGACY-1.pdf",
      ),
      [pdf],
    );
    fireEvent.click(screen.getByRole("button", { name: "Stage batch" }));

    await screen.findByRole("heading", { name: staged.label });
    const post = calls.find(
      (call) => call.key === "POST /api/v1/import-batches",
    );
    const body = JSON.parse(String(post?.init?.body)) as {
      manifest: { records: { document: { sha256: string } }[] };
    };
    expect(body.manifest.records[0].document.sha256).toMatch(/^[0-9a-f]{64}$/);
    expect(
      calls.filter(
        (call) => call.key === "POST /api/v1/import-records/r1/file",
      ),
    ).toHaveLength(1);
  });

  it("lists row problems without calling the API", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, asAdministrator),
      "GET /api/v1/import-batches": () => json(200, { items: [] }),
      "GET /api/v1/departments": departmentsPage,
    });
    renderAt("/imports");

    await screen.findByRole("option", { name: "Computer Science" });
    fillStaging(
      sheet(
        "LEGACY-1,PhD,Heating,,,2019/2021,archived,Rui,rui@example.edu,,,,,other.pdf",
      ),
      [new File(["x"], "LEGACY-1.pdf", { type: "application/pdf" })],
    );
    fireEvent.click(screen.getByRole("button", { name: "Stage batch" }));

    const summary = await screen.findByText(/Fix 3 problems before staging/);
    const list = summary.closest("[role=alert]") as HTMLElement;
    expect(list).toHaveTextContent(
      "Row 2: The research type must be BSc project, Master's thesis or Faculty research.",
    );
    expect(list).toHaveTextContent(
      "Row 2: The academic year must name two consecutive years",
    );
    expect(list).toHaveTextContent(
      "Row 2: The file other.pdf isn't among the files you chose.",
    );
    expect(
      calls.some((call) => call.key === "POST /api/v1/import-batches"),
    ).toBe(false);
  });

  it("shows every server problem, by row where it names a record", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, asAdministrator),
      "GET /api/v1/import-batches": () => json(200, { items: [] }),
      "GET /api/v1/departments": departmentsPage,
      "POST /api/v1/import-batches": () =>
        json(422, {
          error: {
            code: "validation_failed",
            message: "The request is not valid.",
            details: {
              field_errors: [
                {
                  field: "body.manifest.records.0.lead.name",
                  message: "String should have at most 200 characters",
                },
                {
                  field: "body.manifest",
                  message: "The manifest has too many records.",
                },
              ],
            },
            request_id: "req-2",
          },
        }),
    });
    renderAt("/imports");

    await screen.findByRole("option", { name: "Computer Science" });
    fillStaging(
      sheet(
        "LEGACY-1,BSc project,Occupancy-aware heating,,,2019/2020,archived,Rui Researcher,researcher@researchmap.test,,,,,LEGACY-1.pdf",
      ),
      [new File(["%PDF-1.7"], "LEGACY-1.pdf", { type: "application/pdf" })],
    );
    fireEvent.click(screen.getByRole("button", { name: "Stage batch" }));

    const summary = await screen.findByText(/Fix 2 problems before staging/);
    const list = summary.closest("[role=alert]") as HTMLElement;
    expect(list).toHaveTextContent(
      "Row 2: String should have at most 200 characters",
    );
    expect(list).toHaveTextContent(
      "Spreadsheet: The manifest has too many records.",
    );
  });
});
