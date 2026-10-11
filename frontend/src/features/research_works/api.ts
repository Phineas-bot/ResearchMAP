import { requestJson } from "../../api/client";
import type { ResearchType } from "../proposals/api";
import type { SemesterSummary } from "../semesters/api";
import {
  filterKey,
  filterParams,
  type ResearchFilter,
} from "../semesters/filters";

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
  | "supervisor"
  | "examiner"
  | "co_researcher"
  | "research_administrator";

export type WorkStatus = "active" | "completed" | "archived";

export interface ResearchWork {
  id: string;
  title: string;
  research_type: ResearchType;
  status: WorkStatus;
  department: { id: string; code: string; name: string };
  owner: { id: string; display_name: string };
  /** IMPORT: validated historical import (RM-082), with no proposal. */
  origin: "PROPOSAL" | "IMPORT";
  proposal_id: string | null;
  proposal_version_id: string | null;
  proposal_version_number: number | null;
  created_at: string;
  audience: WorkAudience;
  /** Inherited from the proposal (RM-105); null for imported and older works. */
  semester: SemesterSummary | null;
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
  /** It submits a deliverable: performed with a clean file through the submission. */
  requires_submission: boolean;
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
  team: (id: string) => [...researchWorkKeys.all, id, "team"] as const,
  candidates: (id: string, position: CandidateFor, search: string) =>
    [...researchWorkKeys.all, id, "candidates", position, search] as const,
  portfolio: ["research-works", "portfolio"] as const,
  view: (view: ViewKey, filter: ResearchFilter) =>
    [...researchWorkKeys.portfolio, view, ...filterKey(filter)] as const,
  summary: ["research-works", "portfolio", "summary"] as const,
  filteredSummary: (filter: ResearchFilter) =>
    [...researchWorkKeys.summary, ...filterKey(filter)] as const,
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

export type AssignmentRole = "supervisor" | "examiner";
export type CandidateFor = AssignmentRole | "co_researcher";

export interface PersonRef {
  id: string;
  display_name: string;
}

export interface Participation {
  id: string;
  contribution_role: "lead" | "co_researcher";
  person: PersonRef;
  started_at: string;
  /** Null for the lead researcher, whom the system records. */
  added_by: PersonRef | null;
  ended_at: string | null;
  ended_by: PersonRef | null;
  /** Only coordinators and faculty administrators read why it ended. */
  end_reason: string | null;
}

export interface Assignment {
  id: string;
  role: AssignmentRole;
  person: PersonRef;
  started_at: string;
  assigned_by: PersonRef;
  replaces_id: string | null;
  ended_at: string | null;
  ended_by: PersonRef | null;
  end_reason: string | null;
  /** For active assignments, shown to governance: whether the holder still has the role. */
  eligible: boolean | null;
}

export interface Team {
  research_work_id: string;
  team_revision: number;
  can_manage: boolean;
  participants: Participation[];
  assignments: Assignment[];
}

export interface CandidatePage {
  items: PersonRef[];
  page: number;
  page_size: number;
  total: number;
}

export function getTeam(id: string, signal?: AbortSignal): Promise<Team> {
  return requestJson<Team>(`${API}/research-works/${id}/team`, { signal });
}

export function getCandidates(
  id: string,
  position: CandidateFor,
  search: string,
  signal?: AbortSignal,
): Promise<CandidatePage> {
  const query = new URLSearchParams({ for: position, q: search });
  return requestJson<CandidatePage>(
    `${API}/research-works/${id}/candidates?${query.toString()}`,
    { signal },
  );
}

/** One team change; the key makes a retry after a lost response safe. */
export interface TeamCommand {
  csrfToken: string;
  idempotencyKey: string;
  teamRevision: number;
}

function teamPost(
  path: string,
  command: TeamCommand,
  body: Record<string, unknown>,
): Promise<unknown> {
  return requestJson<unknown>(`${API}/research-works/${path}`, {
    method: "POST",
    headers: {
      "X-CSRF-Token": command.csrfToken,
      "Idempotency-Key": command.idempotencyKey,
    },
    body: { ...body, team_revision: command.teamRevision },
    acceptedStatuses: [200, 201],
  });
}

function reasonOf(reason: string): string | null {
  return reason.trim() === "" ? null : reason;
}

export function assignPerson(
  id: string,
  command: TeamCommand,
  request: {
    role: AssignmentRole;
    userId: string;
    replacesId: string | null;
    reason: string;
  },
): Promise<unknown> {
  return teamPost(`${id}/assignments`, command, {
    role: request.role,
    user_id: request.userId,
    replaces_id: request.replacesId,
    reason: request.replacesId ? reasonOf(request.reason) : null,
  });
}

export function endAssignment(
  id: string,
  assignmentId: string,
  command: TeamCommand,
  reason: string,
): Promise<unknown> {
  return teamPost(`${id}/assignments/${assignmentId}/end`, command, {
    reason: reasonOf(reason),
  });
}

export function addCoResearcher(
  id: string,
  command: TeamCommand,
  userId: string,
): Promise<unknown> {
  return teamPost(`${id}/participants`, command, { user_id: userId });
}

export function endParticipation(
  id: string,
  participantId: string,
  command: TeamCommand,
  reason: string,
): Promise<unknown> {
  return teamPost(`${id}/participants/${participantId}/end`, command, {
    reason: reasonOf(reason),
  });
}

export type ViewKey =
  | "mine"
  | "assigned"
  | "department"
  | "faculty"
  | "waiting"
  | "unassigned"
  | "ready_to_archive"
  | "archival";

export interface ViewCount {
  key: ViewKey;
  label: string;
  count: number;
  /** The same count for each research type, for the staff dashboard (RM-105). */
  by_research_type: Record<ResearchType, number>;
}

export interface PortfolioMember {
  id: string;
  display_name: string;
  eligible: boolean | null;
}

export interface PortfolioItem {
  id: string;
  title: string;
  research_type: ResearchType;
  status: WorkStatus;
  owner: PersonRef;
  current_stage: StageRef;
  waiting_for: Workflow["waiting_for"];
  supervisor: PortfolioMember | null;
  examiner: PortfolioMember | null;
  updated_at: string;
  /** Null for imported works and works approved before semesters existed. */
  semester: SemesterSummary | null;
}

export interface PortfolioPage {
  view: ViewKey;
  items: PortfolioItem[];
  page: number;
  page_size: number;
  total: number;
}

/** The active role's views with counts; each count is its list's total. */
export async function getSummary(
  filter: ResearchFilter,
  signal?: AbortSignal,
): Promise<ViewCount[]> {
  const query = new URLSearchParams(filterParams(filter));
  const summary = await requestJson<{ views: ViewCount[] }>(
    `${API}/research-works/summary${query.size ? `?${query}` : ""}`,
    { signal },
  );
  return summary.views;
}

export function listResearchWorks(
  view: ViewKey,
  filter: ResearchFilter,
  signal?: AbortSignal,
): Promise<PortfolioPage> {
  const query = new URLSearchParams([
    ["view", view],
    ["page_size", "100"],
    ...filterParams(filter),
  ]);
  return requestJson<PortfolioPage>(`${API}/research-works?${query}`, {
    signal,
  });
}
