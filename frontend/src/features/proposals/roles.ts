const ROLE_LABELS: Record<string, string> = {
  researcher: "Researcher",
  supervisor: "Supervisor",
  // Retired by RM-100 (supervisors also examine); still named on earlier records.
  reviewer: "Reviewer / Examiner",
  department_coordinator: "Department Coordinator",
  faculty_administrator: "Faculty Administrator / Dean",
  research_administrator: "Research Administrator",
  system_administrator: "System Administrator",
};

/** A role code as people read it, for example "Department Coordinator". */
export function roleLabel(code: string): string {
  return ROLE_LABELS[code] ?? code.replace(/_/g, " ");
}
