import { z } from "zod";

/** Client checks mirror the API; the API stays authoritative (RM-095). */
const name = (max: number) =>
  z
    .string()
    .trim()
    .min(2, "Use at least 2 characters.")
    .max(max, `Use at most ${max} characters.`);
const code = z
  .string()
  .trim()
  .regex(
    /^[A-Z0-9][A-Z0-9_-]{0,19}$/,
    "Use 1 to 20 capital letters, digits, - or _, starting with a letter or digit.",
  );

export const nameSchema = (max = 160) => z.object({ name: name(max) });
export const unitSchema = z.object({ code, name: name(200) });
export const periodSchema = z
  .object({
    code,
    name: name(200),
    starts_on: z.string().min(1, "Choose the first day."),
    ends_on: z.string().min(1, "Choose the last day."),
  })
  .refine((values) => values.ends_on > values.starts_on, {
    path: ["ends_on"],
    message: "The last day must be after the first day.",
  });
