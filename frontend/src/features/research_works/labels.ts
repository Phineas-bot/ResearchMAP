import type { ResearchWork, Workflow, WorkflowRole } from "./api";

/** Who acts next, as the viewer reads it. */
const WAITING_FOR: Record<WorkflowRole, string> = {
  owner: "the researcher",
  supervisor: "the supervisor",
  examiner: "the examiner",
  department_coordinator: "the Department Coordinator",
  faculty_administrator: "the Faculty Administrator / Dean",
  research_administrator: "a Research Administrator",
};

/** Short captions under upcoming stages. */
export const RESPONSIBLE_CAPTION: Record<WorkflowRole, string> = {
  owner: "Researcher",
  supervisor: "Supervisor",
  examiner: "Examiner",
  department_coordinator: "Department Coordinator",
  faculty_administrator: "Faculty Administrator / Dean",
  research_administrator: "Research Administrator",
};

/** The role a stage awaits, before anyone eligible holds it. */
const AWAITED: Record<string, string> = {
  supervisor: "a supervisor",
  examiner: "an examiner",
};

export type NextStep =
  | { kind: "act" }
  | { kind: "finished" }
  | { kind: "awaiting_assignment"; role: string; noun: string }
  | { kind: "own_work"; role: string }
  | { kind: "waiting"; who: string };

/**
 * What the viewer should know about the next step. Until RM-025, supervisor and
 * examiner stages await an assignment: nothing may suggest someone is assigned.
 */
export function nextStep(
  work: ResearchWork,
  workflow: Workflow,
  viewerId: string,
): NextStep {
  const responsible = workflow.waiting_for.responsible;
  if (workflow.actions.length > 0) return { kind: "act" };
  if (responsible === null) return { kind: "finished" };
  if (workflow.waiting_for.awaiting_assignment) {
    return {
      kind: "awaiting_assignment",
      role: AWAITED[responsible],
      noun: responsible,
    };
  }
  if (
    responsible !== "owner" &&
    work.audience === responsible &&
    work.owner.id === viewerId
  ) {
    return { kind: "own_work", role: RESPONSIBLE_CAPTION[responsible] };
  }
  if (responsible === "owner") {
    return {
      kind: "waiting",
      who:
        work.owner.id === viewerId
          ? "you"
          : `the researcher, ${work.owner.display_name}`,
    };
  }
  return { kind: "waiting", who: WAITING_FOR[responsible] };
}

/** Design rule 6: say who can see the work, matching the server's rules. */
export function visibilityOf(work: ResearchWork): string {
  const archival =
    work.status === "completed" || work.status === "archived"
      ? " Research administrators can also see it, now that it is completed."
      : "";
  const who =
    work.audience === "owner"
      ? "You, your research team, your department coordinator and your faculty administrators can see it."
      : "The research team, the department coordinator and the faculty administrators can see it.";
  return who + archival;
}
