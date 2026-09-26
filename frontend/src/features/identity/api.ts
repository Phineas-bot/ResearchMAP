import { isApiProblemError, requestJson } from "../../api/client";

/** Types mirror docs/api/identity-and-authorization.md and the backend schemas. */
export type ScopeLevel = "institution" | "faculty" | "department";

export interface OrganizationUnit {
  id: string;
  code: string;
  name: string;
}

export interface RoleAssignment {
  assignment_id: string;
  role_code: string;
  role_name: string;
  scope: {
    level: ScopeLevel;
    faculty: OrganizationUnit | null;
    department: OrganizationUnit | null;
  };
  starts_at: string;
  ends_at: string | null;
}

export interface ResearcherProfile {
  department: OrganizationUnit;
  faculty: OrganizationUnit;
  researcher_type: "bsc_student" | "masters_student" | "faculty_researcher";
  institutional_identifier: string | null;
  orcid: string | null;
  profile_visibility: "internal" | "restricted";
}

export interface Me {
  user: { id: string; email: string; display_name: string };
  password_change_required: boolean;
  active_role: RoleAssignment | null;
  roles: RoleAssignment[];
  capabilities: string[];
  researcher_profile: ResearcherProfile | null;
  csrf_token: string;
}

export interface AdminUser {
  id: string;
  email: string;
  display_name: string;
  status: "active" | "inactive";
  password_change_required: boolean;
  roles: RoleAssignment[];
  researcher_profile: ResearcherProfile | null;
}

export interface Page<T> {
  items: T[];
  page: number;
  page_size: number;
  total: number;
}

export interface Faculty extends OrganizationUnit {
  status: string;
}

export interface Department extends Faculty {
  faculty_id: string;
}

const API = "/api/v1";

function csrf(token: string): Record<string, string> {
  return { "X-CSRF-Token": token };
}

/** The current session, or null when the visitor is not signed in. */
export async function fetchMe(signal?: AbortSignal): Promise<Me | null> {
  try {
    return await requestJson<Me>(`${API}/me`, { signal });
  } catch (error) {
    if (isApiProblemError(error) && error.code === "authentication_required") {
      return null;
    }
    throw error;
  }
}

export function signIn(email: string, password: string): Promise<Me> {
  return requestJson<Me>(`${API}/auth/sign-in`, {
    method: "POST",
    body: { email, password },
  });
}

export function signOut(csrfToken: string): Promise<void> {
  return requestJson<void>(`${API}/auth/sign-out`, {
    method: "POST",
    headers: csrf(csrfToken),
  });
}

export function changePassword(
  csrfToken: string,
  currentPassword: string,
  newPassword: string,
): Promise<void> {
  return requestJson<void>(`${API}/auth/password`, {
    method: "POST",
    headers: csrf(csrfToken),
    body: { current_password: currentPassword, new_password: newPassword },
  });
}

export function switchActiveRole(
  csrfToken: string,
  assignmentId: string,
): Promise<Me> {
  return requestJson<Me>(`${API}/me/active-role`, {
    method: "PUT",
    headers: csrf(csrfToken),
    body: { assignment_id: assignmentId },
  });
}

export function listUsers(signal?: AbortSignal): Promise<Page<AdminUser>> {
  return requestJson<Page<AdminUser>>(`${API}/admin/users?page_size=100`, {
    signal,
  });
}

export function listDepartments(
  signal?: AbortSignal,
): Promise<Page<Department>> {
  return requestJson<Page<Department>>(`${API}/departments?page_size=100`, {
    signal,
  });
}

export function listFaculties(signal?: AbortSignal): Promise<Page<Faculty>> {
  return requestJson<Page<Faculty>>(`${API}/faculties?page_size=100`, {
    signal,
  });
}

export function createUser(
  csrfToken: string,
  input: { email: string; display_name: string; temporary_password: string },
): Promise<AdminUser> {
  return requestJson<AdminUser>(`${API}/admin/users`, {
    method: "POST",
    headers: csrf(csrfToken),
    body: input,
  });
}

export function setUserStatus(
  csrfToken: string,
  userId: string,
  status: AdminUser["status"],
): Promise<AdminUser> {
  return requestJson<AdminUser>(`${API}/admin/users/${userId}`, {
    method: "PATCH",
    headers: csrf(csrfToken),
    body: { status },
  });
}

export function grantRole(
  csrfToken: string,
  userId: string,
  input: {
    role_code: string;
    faculty_id?: string;
    department_id?: string;
  },
): Promise<AdminUser> {
  return requestJson<AdminUser>(
    `${API}/admin/users/${userId}/role-assignments`,
    { method: "POST", headers: csrf(csrfToken), body: input },
  );
}

export function revokeRole(
  csrfToken: string,
  userId: string,
  assignmentId: string,
): Promise<void> {
  return requestJson<void>(
    `${API}/admin/users/${userId}/role-assignments/${assignmentId}`,
    { method: "DELETE", headers: csrf(csrfToken) },
  );
}
