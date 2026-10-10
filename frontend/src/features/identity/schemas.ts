import { z } from "zod";

import { ROLE_OPTIONS } from "./navigation";

/** Client checks mirror the API's rules for fast feedback; the API stays authoritative. */
export const MIN_PASSWORD_LENGTH = 12;
const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

const newPassword = z
  .string()
  .min(MIN_PASSWORD_LENGTH, `Use at least ${MIN_PASSWORD_LENGTH} characters.`)
  .max(1024, "Use at most 1,024 characters.")
  .refine(
    (value) => value === value.trim(),
    "Remove spaces from the start and end.",
  );

export const signInSchema = z.object({
  email: z.string().trim().min(1, "Enter your email address."),
  password: z.string().min(1, "Enter your password."),
});

/** RM-094: the exact allowed domain; the API applies the same rule. */
export function hasAllowedDomain(
  email: string,
  domains: readonly string[],
): boolean {
  const at = email.trim().toLowerCase().lastIndexOf("@");
  return (
    at > 0 &&
    domains.includes(
      email
        .trim()
        .toLowerCase()
        .slice(at + 1),
    )
  );
}

export function emailCodeSchema(domains: readonly string[]) {
  return z.object({
    email: z
      .string()
      .trim()
      .min(1, "Enter your university email address.")
      .refine(
        (value) => domains.length === 0 || hasAllowedDomain(value, domains),
        domains.length
          ? `Use your address ending in @${domains.join(" or @")}.`
          : "Use your university email address.",
      ),
    code: z.string().trim().min(1, "Enter the personal code from your email."),
  });
}

export const enrollmentSchema = z.object({
  department_id: z.string().min(1, "Choose your department."),
  researcher_type: z.string().min(1, "Choose what best describes you."),
});

export const changePasswordSchema = z
  .object({
    current: z.string().min(1, "Enter your temporary password."),
    next: newPassword,
    confirmation: z.string().min(1, "Enter your new password again."),
  })
  .refine((values) => values.next === values.confirmation, {
    path: ["confirmation"],
    message: "The passwords do not match.",
  });

/** RM-104: ask for a reset link. */
export const forgotPasswordSchema = z.object({
  email: z
    .string()
    .trim()
    .min(1, "Enter your email address.")
    .regex(EMAIL_PATTERN, "Enter an email address like name@example.edu."),
});

/** RM-104: choose a new password from a reset link. */
export const chooseNewPasswordSchema = z
  .object({
    next: newPassword,
    confirmation: z.string().min(1, "Enter your new password again."),
  })
  .refine((values) => values.next === values.confirmation, {
    path: ["confirmation"],
    message: "The passwords do not match.",
  });

export const createUserSchema = z.object({
  email: z
    .string()
    .trim()
    .min(1, "Enter an email address.")
    .regex(EMAIL_PATTERN, "Enter an email address like name@example.edu."),
  display_name: z
    .string()
    .trim()
    .min(1, "Enter a display name.")
    .max(200, "Use at most 200 characters."),
  temporary_password: newPassword,
});

export const grantRoleSchema = z
  .object({ role_code: z.string(), unit_id: z.string() })
  .superRefine((values, context) => {
    const scope = ROLE_OPTIONS.find(
      (option) => option.code === values.role_code,
    )?.scope;
    if (scope && scope !== "institution" && !values.unit_id) {
      context.addIssue({
        code: "custom",
        path: ["unit_id"],
        message:
          scope === "department" ? "Choose a department." : "Choose a faculty.",
      });
    }
  });

/** RM-094: an administrator sets a new temporary password for a password account. */
export const resetPasswordSchema = z.object({
  temporary_password: newPassword,
});

export const researcherProfileSchema = z.object({
  department_id: z.string().min(1, "Choose a department."),
  researcher_type: z.enum(
    ["bsc_student", "masters_student", "faculty_researcher"],
    {
      message: "Choose a researcher type.",
    },
  ),
  institutional_identifier: z
    .string()
    .trim()
    .max(100, "Use at most 100 characters."),
  orcid: z
    .string()
    .trim()
    .refine(
      (value) => value === "" || /^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$/.test(value),
      "Enter an ORCID iD like 0000-0002-1825-0097.",
    ),
  profile_visibility: z.enum(["internal", "restricted"]),
});
