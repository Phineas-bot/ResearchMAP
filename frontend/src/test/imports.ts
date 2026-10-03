import type { Batch, ImportRecord } from "../features/imports/api";

/** Historical import fixtures (RM-082). */
export function importRecord(
  overrides: Partial<ImportRecord> = {},
): ImportRecord {
  return {
    id: "r1",
    ordinal: 1,
    source_id: "LEGACY-1",
    title: "Historical heating study",
    research_type: "BSC_PROJECT",
    academic_year: "2019/2020",
    work_status: "archived",
    abstract: null,
    keywords: [],
    status: "VALID",
    issues: [],
    people: [
      {
        role: "lead",
        name: "Rui Researcher",
        email: "rui@researchmap.test",
        account: { id: "u1", display_name: "Rui Researcher" },
      },
    ],
    research_areas: [
      {
        label: "Building energy",
        area: { id: "a1", display_name: "Building energy" },
      },
    ],
    file: {
      filename: "LEGACY-1.pdf",
      declared_sha256: "a".repeat(64),
      state: "CLEAN",
      sha256: "a".repeat(64),
      size_bytes: 2048,
      media_type: "application/pdf",
      scanned_at: "2026-10-03T09:00:00Z",
    },
    reconciliations: [],
    result: null,
    ...overrides,
  };
}

export function importBatch(overrides: Partial<Batch> = {}): Batch {
  return {
    id: "b1",
    label: "2019 BSc archive",
    department: { id: "cs", code: "CS", name: "Computer Science" },
    state: "VALIDATED",
    record_count: 1,
    created_by: { id: "u9", display_name: "Ari Archivist" },
    created_at: "2026-10-03T08:00:00Z",
    updated_at: "2026-10-03T09:00:00Z",
    schema_version: "researchmap-import-v1",
    manifest_sha256: "b".repeat(64),
    validation_digest: "c".repeat(64),
    validated_at: "2026-10-03T09:00:00Z",
    approval: null,
    committed_by: null,
    committed_at: null,
    superseded_by: null,
    superseded_at: null,
    supersession_rationale: null,
    dry_run: {
      research_works: 1,
      documents: 1,
      co_researchers: 0,
      supervisors: 0,
      research_area_links: 1,
      excluded: 0,
      blocked: 0,
      pending: 0,
    },
    can: {
      stage: true,
      validation: true,
      decide: false,
      commit: false,
      supersede: false,
    },
    records: [importRecord()],
    ...overrides,
  };
}
