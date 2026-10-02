import { z } from "zod";

/** Mirrors the API's request rules for fast feedback; the API stays authoritative. */
export const requestSchema = z.object({
  summary: z
    .string()
    .trim()
    .min(10, "Write at least 10 characters.")
    .max(200, "Use at most 200 characters."),
  plan: z
    .string()
    .trim()
    .min(10, "Write at least 10 characters.")
    .max(1000, "Use at most 1,000 characters."),
  asks_for: z
    .string()
    .trim()
    .min(3, "Write at least 3 characters.")
    .max(500, "Use at most 500 characters."),
  research_output_id: z.string(),
});

export type RequestFormValues = z.output<typeof requestSchema>;
