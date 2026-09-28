import { requestJson } from "../../api/client";
import type { ResearchType } from "../proposals/api";

/** Who completes a workflow stage. Supervisors and examiners need an assignment (RM-025). */
export type WorkflowRole =
  | "owner"
  | "supervisor"
  | "examiner"
  | "department_coordinator"
  | "faculty_administrator"
  | "research_administrator";

/** How the viewer may see a ResearchWork; the server decides. */
export type WorkAudience =
  | "owner"
  | "department_coordinator"
  | "faculty_administrator"
  | "research_administrator";

export type WorkStatus = "active" | "completed" | "archived";

export interface ResearchWork {
  id: string;
  title: string;
  research_type: ResearchType;
  status: WorkStatus;
  department: { id: string; code: string; name: string };
  owner: { id: string; display_name: string };
  proposal_id: string;
  proposal_version_id: string;
  proposal_version_number: number;
  created_at: string;
  audience: WorkAudience;
}

export interface StageRef {
  code: string;
  name: string;
}

export interface WorkflowStage extends StageRef {
  sequence: number;
  responsible: WorkflowRole | null;
  state: "done" | "current" | "upcoming" | "skipped";
  /** When the workflow last entered this stage, for done and current stages. */
  entered_at: string | null;
}

export interface WorkflowAction {
  code: string;
  label: string;
  to_stage: StageRef;
  comment_required: boolean;
}

export interface WorkflowEntry {
  id: string;
  revision: number;
  /** Null for the start of the workflow. */
  action: { code: string; label: string } | null;
  from_stage: StageRef | null;
  to_stage: StageRef;
  actor: { id: string; display_name: string };
  actor_role: string | null;
  comment: string | null;
  occurred_at: string;
}

export interface Workflow {
  research_work_id: string;
  work_status: WorkStatus;
  template: {
    id: string;
    name: string;
    research_type: ResearchType;
    version: number;
    status: string;
    policy_version: string;
  };
  /** Counts transitions; a transition must name the revision it was based on. */
  revision: number;
  current_stage: WorkflowStage;
  waiting_for: {
    responsible: WorkflowRole | null;
    awaiting_assignment: boolean;
  };
  stages: WorkflowStage[];
  /** What the viewer may do now. */
  actions: WorkflowAction[];
  /** Newest first. */
  history: WorkflowEntry[];
}

const API = "/api/v1";

export const researchWorkKeys = {
  all: ["research-works"] as const,
  detail: (id: string) => [...researchWorkKeys.all, id] as const,
  workflow: (id: string) => [...researchWorkKeys.all, id, "workflow"] as const,
};

export function getResearchWork(
  id: string,
  signal?: AbortSignal,
): Promise<ResearchWork> {
  return requestJson<ResearchWork>(`${API}/research-works/${id}`, { signal });
}

export function getWorkflow(
  id: string,
  signal?: AbortSignal,
): Promise<Workflow> {
  return requestJson<Workflow>(`${API}/research-works/${id}/workflow`, {
    signal,
  });
}

/**
 * Perform one workflow action. Reusing the idempotency key for an identical retry
 * returns the recorded result instead of acting twice.
 */
export function performTransition(
  csrfToken: string,
  id: string,
  request: {
    action: string;
    workflowRevision: number;
    comment: string;
    idempotencyKey: string;
  },
): Promise<Workflow> {
  return requestJson<Workflow>(`${API}/research-works/${id}/transitions`, {
    method: "POST",
    headers: {
      "X-CSRF-Token": csrfToken,
      "Idempotency-Key": request.idempotencyKey,
    },
    body: {
      action: request.action,
      workflow_revision: request.workflowRevision,
      comment: request.comment.trim() === "" ? null : request.comment,
    },
    acceptedStatuses: [200, 201],
  });
}
