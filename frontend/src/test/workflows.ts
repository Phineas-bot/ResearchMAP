import type { ResearchType } from "../features/proposals/api";
import type {
  Assignment,
  Participation,
  ResearchWork,
  Team,
  Workflow,
  WorkflowAction,
  WorkflowEntry,
  WorkflowRole,
  WorkflowStage,
  WorkStatus,
} from "../features/research_works/api";

type StageDefinition = [
  code: string,
  name: string,
  responsible: WorkflowRole | null,
];

/** The V1 templates, as migration 20260929_0008 seeds them. */
const TEMPLATES: Record<
  ResearchType,
  { name: string; stages: StageDefinition[] }
> = {
  BSC_PROJECT: {
    name: "BSc project workflow",
    stages: [
      ["ACTIVE_RESEARCH", "Active research", "owner"],
      ["DRAFT_SUBMISSION", "Draft submission", "owner"],
      ["SUPERVISOR_REVIEW", "Supervisor review", "supervisor"],
      ["CORRECTIONS", "Corrections", "owner"],
      ["FINAL_SUBMISSION", "Final submission", "owner"],
      ["FINAL_REVIEW", "Final review", "faculty_administrator"],
      ["COMPLETED", "Completed", "research_administrator"],
      ["ARCHIVED", "Archived", null],
    ],
  },
  MASTERS_THESIS: {
    name: "Master's thesis workflow",
    stages: [
      ["ACTIVE_RESEARCH", "Active research", "owner"],
      ["PROGRESS_REVIEW", "Progress review", "department_coordinator"],
      ["DISSERTATION_SUBMISSION", "Dissertation submission", "owner"],
      ["EXAMINER_REVIEW", "Examiner review", "examiner"],
      ["CORRECTIONS", "Corrections", "owner"],
      ["FINAL_APPROVAL", "Final approval", "faculty_administrator"],
      ["COMPLETED", "Completed", "research_administrator"],
      ["ARCHIVED", "Archived", null],
    ],
  },
  FACULTY_RESEARCH: {
    name: "Faculty research workflow",
    stages: [
      ["ACTIVE_RESEARCH", "Active research", "owner"],
      ["OUTPUT_SUBMISSION", "Output submission", "owner"],
      ["FACULTY_REVIEW", "Faculty review", "faculty_administrator"],
      ["CORRECTIONS", "Corrections", "owner"],
      ["COMPLETED", "Completed", "research_administrator"],
      ["ARCHIVED", "Archived", null],
    ],
  },
};

export function researchWork(
  overrides: Partial<ResearchWork> = {},
): ResearchWork {
  return {
    id: "w1",
    title: "Low-cost sensor networks for campus energy demand",
    research_type: "BSC_PROJECT",
    status: "active",
    department: { id: "cs", code: "CS", name: "Computer Science" },
    owner: { id: "u1", display_name: "Rui Researcher" },
    origin: "PROPOSAL",
    proposal_id: "p1",
    proposal_version_id: "v1",
    proposal_version_number: 1,
    created_at: "2026-09-26T09:00:00Z",
    audience: "owner",
    semester: null,
    ...overrides,
  };
}

/** The start of every workflow: approval by the department coordinator. */
export const started: WorkflowEntry = {
  id: "h1",
  revision: 0,
  action: null,
  from_stage: null,
  to_stage: { code: "ACTIVE_RESEARCH", name: "Active research" },
  actor: { id: "u5", display_name: "Cora Coordinator" },
  actor_role: "department_coordinator",
  comment: null,
  occurred_at: "2026-09-26T09:00:00Z",
};

/** A workflow at this stage; earlier stages are done, later ones upcoming. */
export function workflowAt(
  code: string,
  {
    template = "BSC_PROJECT",
    actions = [],
    revision = 0,
    history = [started],
    work_status = "active",
  }: {
    template?: ResearchType;
    actions?: WorkflowAction[];
    revision?: number;
    history?: WorkflowEntry[];
    work_status?: WorkStatus;
  } = {},
): Workflow {
  const definition = TEMPLATES[template];
  const index = definition.stages.findIndex(([stage]) => stage === code);
  const stages: WorkflowStage[] = definition.stages.map(
    ([stage, name, responsible], position) => ({
      code: stage,
      name,
      sequence: position + 1,
      responsible,
      state:
        position < index ? "done" : position === index ? "current" : "upcoming",
      entered_at: position <= index ? "2026-09-27T10:00:00Z" : null,
    }),
  );
  const current = stages[index];
  return {
    research_work_id: "w1",
    work_status,
    template: {
      id: `t-${template}`,
      name: definition.name,
      research_type: template,
      version: 1,
      status: "active",
      policy_version: "v1-implementation-policies@2026-09-21",
    },
    revision,
    current_stage: current,
    waiting_for: {
      responsible: current.responsible,
      awaiting_assignment:
        current.responsible === "supervisor" ||
        current.responsible === "examiner",
    },
    stages,
    actions,
    history,
  };
}

const PERSON = {
  rui: { id: "u1", display_name: "Rui Researcher" },
  cora: { id: "u5", display_name: "Cora Coordinator" },
  sam: { id: "u7", display_name: "Sam Supervisor" },
  cleo: { id: "u8", display_name: "Cleo Colleague" },
};

export const lead: Participation = {
  id: "pt1",
  contribution_role: "lead",
  person: PERSON.rui,
  started_at: "2026-09-26T09:00:00Z",
  added_by: null,
  ended_at: null,
  ended_by: null,
  end_reason: null,
};

export const coResearcher: Participation = {
  id: "pt2",
  contribution_role: "co_researcher",
  person: PERSON.cleo,
  started_at: "2026-09-27T09:00:00Z",
  added_by: PERSON.cora,
  ended_at: null,
  ended_by: null,
  end_reason: null,
};

export const supervisor: Assignment = {
  id: "as1",
  role: "supervisor",
  person: PERSON.sam,
  started_at: "2026-09-27T10:00:00Z",
  assigned_by: PERSON.cora,
  replaces_id: null,
  ended_at: null,
  ended_by: null,
  end_reason: null,
  eligible: true,
};

/** The team of research work w1: by default only its lead researcher. */
export function teamOf(overrides: Partial<Team> = {}): Team {
  return {
    research_work_id: "w1",
    team_revision: 0,
    can_manage: false,
    participants: [lead],
    assignments: [],
    ...overrides,
  };
}
