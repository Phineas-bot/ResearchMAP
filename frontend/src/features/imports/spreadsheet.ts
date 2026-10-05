/**
 * Spreadsheet to researchmap-import-v1 manifest (RM-095).
 *
 * A Research Administrator fills the CSV template in Excel or any spreadsheet program
 * and picks the saved file together with the record files. Everything is checked here
 * first, so problems come back as "Row 4: …" instead of manifest paths. The server still
 * validates the manifest it receives.
 */

export const TEMPLATE_COLUMNS = [
  "source_id",
  "research_type",
  "title",
  "abstract",
  "keywords",
  "academic_year",
  "status",
  "lead_name",
  "lead_email",
  "co_researchers",
  "supervisor_name",
  "supervisor_email",
  "research_areas",
  "file_name",
] as const;

type Column = (typeof TEMPLATE_COLUMNS)[number];

const REQUIRED: readonly Column[] = [
  "source_id",
  "research_type",
  "title",
  "academic_year",
  "status",
  "lead_name",
  "lead_email",
  "file_name",
];

const LABELS: Record<Column, string> = {
  source_id: "source ID",
  research_type: "research type",
  title: "title",
  abstract: "abstract",
  keywords: "keywords",
  academic_year: "academic year",
  status: "status",
  lead_name: "lead name",
  lead_email: "lead email",
  co_researchers: "co-researchers",
  supervisor_name: "supervisor name",
  supervisor_email: "supervisor email",
  research_areas: "research areas",
  file_name: "file name",
};

const MAX_RECORDS = 500;
const SOURCE_ID = /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,119}$/;
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const YEAR = /^(\d{4})\/(\d{4})$/;
const NAMED_EMAIL = /^(.+?)\s*<\s*([^<>\s]+)\s*>$/;

const RESEARCH_TYPES: Record<string, string> = {
  bsc_project: "BSC_PROJECT",
  "bsc project": "BSC_PROJECT",
  masters_thesis: "MASTERS_THESIS",
  "master's thesis": "MASTERS_THESIS",
  "masters thesis": "MASTERS_THESIS",
  faculty_research: "FACULTY_RESEARCH",
  "faculty research": "FACULTY_RESEARCH",
};

/** The template as a downloadable CSV. The BOM makes Excel read accents correctly. */
export const TEMPLATE_HREF = `data:text/csv;charset=utf-8,${encodeURIComponent(
  "\uFEFF" + TEMPLATE_COLUMNS.join(",") + "\r\n",
)}`;

export interface RowProblem {
  /** The spreadsheet row, counting the header as row 1. */
  row: number;
  message: string;
}

export interface ManifestRecord {
  source_id: string;
  research_type: string;
  title: string;
  abstract?: string;
  keywords: string[];
  academic_year: string;
  status: string;
  lead: { name: string; email: string };
  co_researchers: { name: string; email: string }[];
  supervisor?: { name: string; email: string };
  research_areas: string[];
  document: { filename: string; sha256: string };
}

export interface Conversion {
  manifest: {
    schema: "researchmap-import-v1";
    records: ManifestRecord[];
  } | null;
  problems: RowProblem[];
}

/** Comma- or semicolon-separated values with quoted fields (RFC 4180). */
export function parseCsv(text: string): string[][] {
  const source = text.replace(/^\uFEFF/, "");
  const firstLine = source.split(/\r?\n/, 1)[0] ?? "";
  const delimiter =
    (firstLine.match(/;/g) ?? []).length > (firstLine.match(/,/g) ?? []).length
      ? ";"
      : ",";
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let quoted = false;
  for (let index = 0; index < source.length; index += 1) {
    const char = source[index];
    if (quoted) {
      if (char === '"' && source[index + 1] === '"') {
        field += '"';
        index += 1;
      } else if (char === '"') {
        quoted = false;
      } else {
        field += char;
      }
    } else if (char === '"') {
      quoted = true;
    } else if (char === delimiter) {
      row.push(field);
      field = "";
    } else if (char === "\n" || char === "\r") {
      if (char === "\r" && source[index + 1] === "\n") index += 1;
      row.push(field);
      rows.push(row);
      row = [];
      field = "";
    } else {
      field += char;
    }
  }
  if (field !== "" || row.length > 0) {
    row.push(field);
    rows.push(row);
  }
  return rows.filter((cells) => cells.some((cell) => cell.trim() !== ""));
}

function list(value: string): string[] {
  return value
    .split(";")
    .map((item) => item.trim())
    .filter(Boolean);
}

/**
 * Turn parsed rows and the chosen files' checksums into a manifest, or explain every
 * problem by row. `checksums` maps each chosen file's name to its SHA-256.
 */
export function convertRows(
  rows: string[][],
  checksums: ReadonlyMap<string, string>,
): Conversion {
  const problems: RowProblem[] = [];
  const header = (rows[0] ?? []).map((cell) => cell.trim().toLowerCase());
  const missing = REQUIRED.filter((column) => !header.includes(column));
  if (rows.length === 0 || missing.length > 0) {
    return {
      manifest: null,
      problems: [
        {
          row: 1,
          message:
            rows.length === 0
              ? "The spreadsheet is empty. Start from the template."
              : `The header row is missing these columns: ${missing.join(", ")}. Start from the template.`,
        },
      ],
    };
  }
  const body = rows.slice(1);
  if (body.length === 0) {
    problems.push({
      row: 2,
      message: "Add at least one record below the header row.",
    });
  }
  if (body.length > MAX_RECORDS) {
    problems.push({
      row: MAX_RECORDS + 2,
      message: `A batch holds at most ${MAX_RECORDS} records. Split the spreadsheet.`,
    });
  }
  const seen = new Map<string, number>();
  const records: ManifestRecord[] = [];
  body.forEach((cells, offset) => {
    const row = offset + 2;
    const value = (column: Column) => {
      const index = header.indexOf(column);
      return index < 0 ? "" : (cells[index] ?? "").trim();
    };
    const say = (message: string) => problems.push({ row, message });
    for (const column of REQUIRED) {
      if (!value(column)) say(`Fill in the ${LABELS[column]}.`);
    }
    const sourceId = value("source_id");
    if (sourceId && !SOURCE_ID.test(sourceId)) {
      say(
        "The source ID may use letters, digits and . _ : / - only, start with a letter or digit, and be at most 120 characters.",
      );
    }
    if (sourceId && seen.has(sourceId)) {
      say(
        `The source ID ${sourceId} is already used on row ${seen.get(sourceId)}.`,
      );
    } else if (sourceId) {
      seen.set(sourceId, row);
    }
    const typeText = value("research_type");
    const researchType =
      RESEARCH_TYPES[typeText.toLowerCase().replace(/\s+/g, " ")] ??
      (Object.values(RESEARCH_TYPES).includes(typeText.toUpperCase())
        ? typeText.toUpperCase()
        : null);
    if (typeText && !researchType) {
      say(
        "The research type must be BSc project, Master's thesis or Faculty research.",
      );
    }
    const title = value("title");
    if (title.length > 300) say("Keep the title to 300 characters or fewer.");
    const abstract = value("abstract");
    if (abstract.length > 5000)
      say("Keep the abstract to 5,000 characters or fewer.");
    const keywords = list(value("keywords"));
    if (keywords.length > 20) say("Use at most 20 keywords.");
    if (keywords.some((item) => item.length > 100)) {
      say("Keep each keyword to 100 characters or fewer.");
    }
    const year = value("academic_year");
    const match = YEAR.exec(year);
    if (year && (!match || Number(match[2]) !== Number(match[1]) + 1)) {
      say("The academic year must name two consecutive years, like 2019/2020.");
    }
    const status = value("status").toLowerCase();
    if (status && status !== "completed" && status !== "archived") {
      say("The status must be completed or archived.");
    }
    const leadEmail = value("lead_email").toLowerCase();
    if (leadEmail && !EMAIL.test(leadEmail)) {
      say("The lead email isn't an email address.");
    }
    const coResearchers: { name: string; email: string }[] = [];
    for (const item of list(value("co_researchers"))) {
      const named = NAMED_EMAIL.exec(item);
      if (!named || !EMAIL.test(named[2])) {
        say(`Write each co-researcher as Name <email>: "${item}" isn't.`);
      } else {
        coResearchers.push({
          name: named[1].trim(),
          email: named[2].toLowerCase(),
        });
      }
    }
    if (coResearchers.length > 10) say("Name at most 10 co-researchers.");
    const emails = [leadEmail, ...coResearchers.map((person) => person.email)];
    if (new Set(emails).size !== emails.length) {
      say("The lead and co-researchers must be different people.");
    }
    const supervisorName = value("supervisor_name");
    const supervisorEmail = value("supervisor_email").toLowerCase();
    if (Boolean(supervisorName) !== Boolean(supervisorEmail)) {
      say(
        "Give the supervisor's name and email together, or leave both empty.",
      );
    } else if (supervisorEmail && !EMAIL.test(supervisorEmail)) {
      say("The supervisor email isn't an email address.");
    }
    const areas = list(value("research_areas"));
    if (areas.length > 10) say("Use at most 10 research areas.");
    const fileName = value("file_name");
    const sha256 = checksums.get(fileName);
    if (fileName && !sha256) {
      say(`The file ${fileName} isn't among the files you chose.`);
    }
    records.push({
      source_id: sourceId,
      research_type: researchType ?? typeText,
      title,
      ...(abstract ? { abstract } : {}),
      keywords,
      academic_year: year,
      status,
      lead: { name: value("lead_name"), email: leadEmail },
      co_researchers: coResearchers,
      ...(supervisorEmail
        ? { supervisor: { name: supervisorName, email: supervisorEmail } }
        : {}),
      research_areas: areas,
      document: { filename: fileName, sha256: sha256 ?? "" },
    });
  });
  return problems.length > 0
    ? { manifest: null, problems }
    : { manifest: { schema: "researchmap-import-v1", records }, problems };
}

/** The spreadsheet row a server manifest error points at, such as manifest.records.3.title. */
export function rowOfManifestField(field: string): number | null {
  const match = /^manifest\.records\.(\d+)/.exec(field);
  return match ? Number(match[1]) + 2 : null;
}

function readBytes(file: File): Promise<ArrayBuffer> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as ArrayBuffer);
    reader.onerror = () => reject(reader.error ?? new Error("unreadable"));
    reader.readAsArrayBuffer(file);
  });
}

export function readCsvText(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error ?? new Error("unreadable"));
    reader.readAsText(file);
  });
}

export async function sha256Hex(file: File): Promise<string> {
  // Copy into this realm's Uint8Array: test DOMs hand back a foreign ArrayBuffer.
  const bytes = Uint8Array.from(new Uint8Array(await readBytes(file)));
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(digest)]
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}
