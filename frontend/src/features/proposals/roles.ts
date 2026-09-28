const ROLE_LABELS: Record<string, string> = {
  department_coordinator: "Department Coordinator",
};

/** A role code as people read it, for example "Department Coordinator". */
export function roleLabel(code: string): string {
  return ROLE_LABELS[code] ?? code.replace(/_/g, " ");
}
