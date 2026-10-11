import { z } from "zod";

/** Mirrors the API's proposal rules for fast feedback; the API stays authoritative. */
export const MAX_KEYWORDS = 10;
const MAX_KEYWORD_LENGTH = 50;
const MAX_TEXT = 5000;

export function parseKeywords(value: string): string[] {
  return value
    .split(",")
    .map((keyword) => keyword.trim())
    .filter(Boolean);
}

function keywordProblem(keywords: string[]): string | null {
  if (keywords.length > MAX_KEYWORDS) {
    return `Use at most ${MAX_KEYWORDS} keywords.`;
  }
  if (keywords.some((keyword) => keyword.length > MAX_KEYWORD_LENGTH)) {
    return `Each keyword must be at most ${MAX_KEYWORD_LENGTH} characters.`;
  }
  const normalized = keywords.map((keyword) => keyword.toLowerCase());
  if (new Set(normalized).size !== normalized.length) {
    return "Keywords must be unique.";
  }
  return null;
}

export const proposalSchema = z.object({
  research_type: z.enum(["BSC_PROJECT", "MASTERS_THESIS", "FACULTY_RESEARCH"]),
  semester_id: z.string().min(1, "Choose a semester."),
  title: z
    .string()
    .trim()
    .min(1, "Enter a title.")
    .max(300, "Use at most 300 characters."),
  abstract: z.string().trim().max(MAX_TEXT, "Use at most 5,000 characters."),
  keywords: z
    .string()
    .superRefine((value, context) => {
      const problem = keywordProblem(parseKeywords(value));
      if (problem) context.addIssue({ code: "custom", message: problem });
    })
    .transform(parseKeywords),
  methodology_summary: z
    .string()
    .trim()
    .max(MAX_TEXT, "Use at most 5,000 characters."),
});

export type ProposalFormInput = z.input<typeof proposalSchema>;
export type ProposalFormValues = z.output<typeof proposalSchema>;
