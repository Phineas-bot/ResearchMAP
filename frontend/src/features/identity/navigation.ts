/**
 * Role-aware navigation derived from the active role's capabilities.
 *
 * This only decides what to show. The backend enforces every capability and
 * scope, so a hidden link is never the thing that protects a resource.
 */
export interface NavigationItem {
  to: string;
  label: string;
  capability: string | readonly string[] | null;
}

const SEARCH_CAPABILITIES = [
  "workspace.research",
  "workspace.supervision",
  "workspace.review",
  "workspace.department",
  "workspace.faculty",
  "workspace.research_administration",
] as const;

const SUPERVISION_CAPABILITIES = [
  "workspace.supervision",
  "workspace.review",
] as const;

const COVERAGE_CAPABILITIES = [
  "workspace.department",
  "workspace.faculty",
  "workspace.research_administration",
] as const;

// Research administrators stage and commit; the department and faculty approve (RM-082).
const IMPORT_CAPABILITIES = [
  "workspace.department",
  "workspace.faculty",
  "workspace.research_administration",
] as const;

// RM-102: only institution administrators search the audit.
const AUDIT_CAPABILITIES = [
  "workspace.research_administration",
  "identity.administration",
] as const;

export const NAVIGATION: readonly NavigationItem[] = [
  { to: "/workspace", label: "Dashboard", capability: null },
  { to: "/proposals", label: "Proposals", capability: "workspace.research" },
  // Every role with research works opens the same portfolio, filtered by the server.
  { to: "/research", label: "Research", capability: "workspace.research" },
  { to: "/discover", label: "Discover", capability: SEARCH_CAPABILITIES },
  // Requests are sent and answered only while acting as a researcher (RM-061).
  {
    to: "/collaboration",
    label: "Collaboration",
    capability: "workspace.research",
  },
  { to: "/coverage", label: "Coverage", capability: COVERAGE_CAPABILITIES },
  { to: "/audit", label: "Audit", capability: AUDIT_CAPABILITIES },
  {
    to: "/imports",
    label: "Historical import",
    capability: IMPORT_CAPABILITIES,
  },
  // Supervisors also examine (RM-100): one link to the review workspace for both.
  {
    to: "/research-reviews",
    label: "Supervision",
    capability: SUPERVISION_CAPABILITIES,
  },
  {
    to: "/review-queue",
    label: "Review queue",
    capability: "workspace.department",
  },
  {
    to: "/research",
    label: "Research portfolio",
    capability: "workspace.department",
  },
  {
    to: "/research",
    label: "Research portfolio",
    capability: "workspace.faculty",
  },
  {
    to: "/research-reviews",
    label: "Research reviews",
    capability: "workspace.faculty",
  },
  { to: "/standards", label: "Standards", capability: "workspace.faculty" },
  {
    to: "/publication-requests",
    label: "Publication requests",
    capability: "workspace.faculty",
  },
  {
    to: "/research",
    label: "Research portfolio",
    capability: "workspace.research_administration",
  },
  {
    to: "/research-administration",
    label: "Reference data",
    capability: "workspace.research_administration",
  },
  {
    to: "/admin/users",
    label: "User administration",
    capability: "identity.administration",
  },
];

export function navigationFor(
  capabilities: readonly string[],
): NavigationItem[] {
  return NAVIGATION.filter(
    (item) =>
      item.capability === null ||
      (typeof item.capability === "string"
        ? capabilities.includes(item.capability)
        : item.capability.some((capability) =>
            capabilities.includes(capability),
          )),
  );
}

export const ROLE_OPTIONS: readonly {
  code: string;
  name: string;
  scope: "institution" | "faculty" | "department";
}[] = [
  { code: "researcher", name: "Researcher", scope: "department" },
  { code: "supervisor", name: "Supervisor", scope: "department" },
  {
    code: "department_coordinator",
    name: "Department Coordinator",
    scope: "department",
  },
  {
    code: "faculty_administrator",
    name: "Faculty Administrator / Dean",
    scope: "faculty",
  },
  {
    code: "research_administrator",
    name: "Research Administrator",
    scope: "institution",
  },
  {
    code: "system_administrator",
    name: "System Administrator",
    scope: "institution",
  },
];

export function describeScope(role: {
  scope: {
    level: string;
    faculty: { name: string } | null;
    department: { name: string } | null;
  };
}): string {
  if (role.scope.department) return role.scope.department.name;
  if (role.scope.faculty) return role.scope.faculty.name;
  return "Institution";
}
