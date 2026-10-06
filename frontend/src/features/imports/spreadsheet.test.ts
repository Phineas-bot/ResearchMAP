import { describe, expect, it } from "vitest";

import {
  convertRows,
  parseCsv,
  rowOfManifestField,
  sha256Hex,
  TEMPLATE_COLUMNS,
  TEMPLATE_HREF,
} from "./spreadsheet";

const HEADER = TEMPLATE_COLUMNS.join(",");
const SHA = "a".repeat(64);
const checksums = new Map([["heating.pdf", SHA]]);

function row(overrides: Record<string, string> = {}): string {
  const values: Record<string, string> = {
    source_id: "LEGACY-2019-001",
    research_type: "BSc project",
    title: "Occupancy-aware heating",
    abstract: "",
    keywords: "energy demand; heating",
    academic_year: "2019/2020",
    status: "Archived",
    lead_name: "Rui Researcher",
    lead_email: "Rui@Example.edu",
    co_researchers: "Mia Math <mia@example.edu>",
    supervisor_name: "Cora Coordinator",
    supervisor_email: "cora@example.edu",
    research_areas: "Building energy",
    file_name: "heating.pdf",
    ...overrides,
  };
  return TEMPLATE_COLUMNS.map((column) => {
    const value = values[column];
    return /[",;\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value;
  }).join(",");
}

describe("spreadsheet import (RM-095)", () => {
  it("turns a filled template into a manifest", () => {
    const { manifest, problems } = convertRows(
      parseCsv(`\uFEFF${HEADER}\r\n${row()}\r\n`),
      checksums,
    );

    expect(problems).toEqual([]);
    expect(manifest).toEqual({
      schema: "researchmap-import-v1",
      records: [
        {
          source_id: "LEGACY-2019-001",
          research_type: "BSC_PROJECT",
          title: "Occupancy-aware heating",
          keywords: ["energy demand", "heating"],
          academic_year: "2019/2020",
          status: "archived",
          lead: { name: "Rui Researcher", email: "rui@example.edu" },
          co_researchers: [{ name: "Mia Math", email: "mia@example.edu" }],
          supervisor: { name: "Cora Coordinator", email: "cora@example.edu" },
          research_areas: ["Building energy"],
          document: { filename: "heating.pdf", sha256: SHA },
        },
      ],
    });
  });

  it("reads semicolon-separated files, as Excel saves them in French", () => {
    const semicolons = `${TEMPLATE_COLUMNS.join(";")}\n${[
      "S-1",
      "MASTERS_THESIS",
      "Thèse, version finale",
      "",
      '"énergie; bâtiments"',
      "2020/2021",
      "completed",
      "Rui",
      "rui@example.edu",
      "",
      "",
      "",
      "",
      "heating.pdf",
    ].join(";")}\n`;

    const { manifest, problems } = convertRows(parseCsv(semicolons), checksums);

    expect(problems).toEqual([]);
    expect(manifest?.records[0]).toMatchObject({
      research_type: "MASTERS_THESIS",
      title: "Thèse, version finale",
      keywords: ["énergie", "bâtiments"],
      co_researchers: [],
      research_areas: [],
    });
    expect(manifest?.records[0]).not.toHaveProperty("supervisor");
  });

  it("explains every problem by spreadsheet row", () => {
    const rows = parseCsv(
      [
        HEADER,
        row({ academic_year: "2019/2021", research_type: "PhD" }),
        row({ source_id: "LEGACY-2019-001", file_name: "missing.pdf" }),
        row({
          source_id: "S 3",
          title: "",
          co_researchers: "Rui Researcher <rui@example.edu>; Someone",
          supervisor_email: "",
        }),
      ].join("\n"),
    );

    const { manifest, problems } = convertRows(rows, checksums);

    expect(manifest).toBeNull();
    expect(problems).toEqual([
      {
        row: 2,
        message:
          "The research type must be BSc project, Master's thesis or Faculty research.",
      },
      {
        row: 2,
        message:
          "The academic year must name two consecutive years, like 2019/2020.",
      },
      {
        row: 3,
        message: "The source ID LEGACY-2019-001 is already used on row 2.",
      },
      {
        row: 3,
        message: "The file missing.pdf isn't among the files you chose.",
      },
      { row: 4, message: "Fill in the title." },
      {
        row: 4,
        message:
          "The source ID may use letters, digits and . _ : / - only, start with a letter or digit, and be at most 120 characters.",
      },
      {
        row: 4,
        message: 'Write each co-researcher as Name <email>: "Someone" isn\'t.',
      },
      {
        row: 4,
        message: "The lead and co-researchers must be different people.",
      },
      {
        row: 4,
        message:
          "Give the supervisor's name and email together, or leave both empty.",
      },
    ]);
  });

  it("asks for the template when columns are missing", () => {
    const { problems } = convertRows(
      parseCsv("source_id,title\nS-1,T\n"),
      checksums,
    );

    expect(problems).toHaveLength(1);
    expect(problems[0].message).toContain("research_type");
    expect(problems[0].message).toContain("Start from the template.");
  });

  it("maps server manifest errors back to rows and offers the template", () => {
    expect(rowOfManifestField("manifest.records.3.title")).toBe(5);
    expect(rowOfManifestField("manifest.schema")).toBeNull();
    expect(decodeURIComponent(TEMPLATE_HREF.split(",", 2)[1])).toBe(
      "\uFEFF" + HEADER + "\r\n",
    );
  });

  it("computes a file's SHA-256", async () => {
    const file = new File(["abc"], "abc.txt");

    await expect(sha256Hex(file)).resolves.toBe(
      "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    );
  });
});
