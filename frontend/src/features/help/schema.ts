import { z } from "zod";

/** Mirrors the API's question rule for fast feedback; the API stays authoritative. */
export const helpQuestionSchema = z.object({
  question: z
    .string()
    .trim()
    .min(3, "Write at least 3 characters.")
    .max(500, "Use at most 500 characters."),
});

export type HelpQuestionValues = z.output<typeof helpQuestionSchema>;
