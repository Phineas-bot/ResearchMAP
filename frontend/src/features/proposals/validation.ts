import type { RevisionContent } from "./api";

export const MAX_KEYWORDS = 10;

export type FieldErrors = Partial<Record<"title" | "keywords", string>>;

/** Mirrors the server's rules for fast feedback; the server remains authoritative. */
export function validateRevision(values: RevisionContent): FieldErrors {
  const errors: FieldErrors = {};
  if (!values.title.trim()) {
    errors.title = "Enter a title.";
  } else if (values.title.length > 300) {
    errors.title = "Use at most 300 characters.";
  }
  const normalized = values.keywords.map((keyword) => keyword.toLowerCase());
  if (values.keywords.length > MAX_KEYWORDS) {
    errors.keywords = `Use at most ${MAX_KEYWORDS} keywords.`;
  } else if (values.keywords.some((keyword) => keyword.length > 50)) {
    errors.keywords = "Each keyword must be at most 50 characters.";
  } else if (new Set(normalized).size !== normalized.length) {
    errors.keywords = "Keywords must be unique.";
  }
  return errors;
}
