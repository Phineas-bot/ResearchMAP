import type { AssistanceReport, Claim } from "../features/ai_assistance/api";
import type {
  ProcessingSummary,
  SubmissionVersion,
} from "../features/submissions/api";
import { type Handler, json } from "./api";
import { researchWork, workflowAt } from "./workflows";

export function cleanVersion(
  overrides: Partial<SubmissionVersion> = {},
): SubmissionVersion {
  return {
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
    ...overrides,
  };
}

export function textReady(versionId: string): ProcessingSummary {
  const run = {
    id: `run-${versionId}`,
    submission_version_id: versionId,
    retry_of_run_id: null,
    status: "COMPLETE" as const,
    warnings: [],
    failure: null,
    artifacts: {
      text_sha256: "a".repeat(64),
      page_count: 1,
      character_count: 200,
      section_count: 0,
      reference_count: 0,
      chunk_count: 1,
      active_for_retrieval: true,
    },
    queued_at: "2026-09-28T10:01:00Z",
    started_at: "2026-09-28T10:01:01Z",
    completed_at: "2026-09-28T10:01:02Z",
    can_retry: false,
  };
  return { submission_version_id: versionId, current: run, runs: [run] };
}

export function claim(overrides: Partial<Claim> = {}): Claim {
  return {
    kind: "SUMMARY",
    text: "The report schedules heating from building occupancy.",
    field: null,
    keywords: null,
    research_area: null,
    confidence: null,
    support: "SUPPORTED",
    unsupported_reason: null,
    evidence: [
      {
        reference: "passage:0",
        version_number: 1,
        page_number: 1,
        start_offset: 0,
        end_offset: 120,
        excerpt: "Occupancy-aware heating schedules for teaching buildings.",
      },
    ],
    ...overrides,
  };
}

export function assistanceReport(
  overrides: Partial<AssistanceReport> = {},
): AssistanceReport {
  return {
    id: "ai-1",
    task: "SUMMARY",
    status: "COMPLETE",
    unavailable_reason: null,
    version_number: 1,
    compared_version_number: null,
    related_work: null,
    requested_by: { id: "u1", display_name: "Rui Researcher" },
    requested_at: "2026-09-28T11:00:00Z",
    completed_at: "2026-09-28T11:00:05Z",
    claims: [claim()],
    provenance: {
      provider: "local-llm",
      provider_locality: "local",
      model: "llama-3.1-8b-instruct",
      model_revision: "Q4_K_M-2024-07-23",
      prompt_template_id: "summarize_document",
      prompt_template_version: 1,
      policy_version: "v1-implementation-policies-2026-09-21",
      output_schema: "SummarizeDocumentOutput",
      output_schema_version: 1,
      attempts: 1,
    },
    passages: { used: 1, total: 1 },
    stale: false,
    stale_reasons: [],
    limitations: [
      "AI assistance is advisory: it informs a person's judgement and does not decide anything.",
    ],
    ...overrides,
  };
}

export const assistanceOn = () =>
  json(200, {
    state: "available",
    provider: "local-llm",
    model: "llama-3.1-8b-instruct",
  });

/** The ResearchWork page with one requirement holding these versions. */
export function workWithVersions(
  versions: SubmissionVersion[],
): Record<string, Handler> {
  return {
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
            submitted_at: null,
            corrections_from: null,
            is_next: false,
            can_upload: false,
            submitted_version_id: null,
            submittable_version_id: null,
            versions,
          },
        ],
        upload_policy: { max_bytes: 52428800, allowed_types: ["pdf", "docx"] },
      }),
  };
}
