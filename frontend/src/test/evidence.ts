import type {
  CheckMatch,
  CheckReport,
  CheckSummary,
} from "../features/evidence/api";
import { json } from "./api";

export const PROVENANCE = {
  model: {
    name: "sentence-transformers/all-MiniLM-L6-v2",
    revision: "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
    weights_sha256:
      "53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db",
    dimensions: 384,
  },
  preprocessing_version: "proposal-text-v1",
  ranking_version: "overlap-ranking-v1",
  corpus: {
    definition: "owner-proposals-v1",
    size: 2,
    digest: "d".repeat(64),
    department_name: null,
  },
  started_at: "2026-09-21T11:00:00Z",
} as const;

/** A finished owner check of revision 2 of proposal p1. */
export function check(overrides: Partial<CheckSummary> = {}): CheckSummary {
  return {
    id: "c1",
    proposal_id: "p1",
    version_id: "v2",
    version_number: 2,
    scope: "owner",
    origin: "request",
    state: "completed",
    out_of_date: false,
    reference_version_number: 2,
    requested_at: "2026-09-21T11:00:00Z",
    requested_by: { id: "u1", display_name: "Rui Researcher" },
    completed_at: "2026-09-21T11:00:05Z",
    failure_reference: null,
    provenance: {
      ...PROVENANCE,
      model: { ...PROVENANCE.model },
      corpus: { ...PROVENANCE.corpus },
    },
    ...overrides,
  };
}

export function match(overrides: Partial<CheckMatch> = {}): CheckMatch {
  return {
    ordinal: 1,
    proposal_id: "p2",
    version_id: "v7",
    version_number: 1,
    title: "Forecasting electricity demand in campus buildings",
    researcher_name: null,
    research_type: "BSC_PROJECT",
    same_research_type: false,
    status: "draft",
    submitted_at: null,
    saved_at: "2026-09-18T09:00:00Z",
    excerpt:
      "Facilities staff only see monthly electricity bills for campus buildings.",
    topic: { similarity: 0.78, shared_terms: ["campus buildings", "demand"] },
    method: { similarity: 0.41, shared_terms: ["meter readings"] },
    shared_keywords: ["energy demand"],
    score: 0.6,
    ...overrides,
  };
}

export function report(
  overrides: Partial<CheckReport> = {},
  base: CheckSummary = check(),
): CheckReport {
  return {
    ...base,
    matches: [
      match(),
      match({
        ordinal: 2,
        proposal_id: "p3",
        version_id: "v8",
        title: "Book recommendations for the university library",
        excerpt: "Students struggle to find relevant books.",
        topic: { similarity: 0.12, shared_terms: [] },
        method: { similarity: null, shared_terms: [] },
        shared_keywords: [],
        same_research_type: true,
        research_type: "MASTERS_THESIS",
      }),
    ],
    earlier_runs: [],
    ...overrides,
  };
}

/** The list endpoint's answer for one proposal. */
export function latest(proposalId: string, summary: CheckSummary | null) {
  return () =>
    json(200, { items: [{ proposal_id: proposalId, latest: summary }] });
}

export const noChecks = () => json(200, { items: [] });
