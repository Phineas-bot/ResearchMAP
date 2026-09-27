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
