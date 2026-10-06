import type {
  FieldErrors,
  FieldValues,
  Path,
  UseFormSetError,
} from "react-hook-form";

import { isApiProblemError } from "../api/client";
import type { SummaryItem } from "./ErrorSummary";

export interface FormField<T extends FieldValues> {
  name: Path<T>;
  id: string;
  label: string;
  /** The API's name for this field when it differs from the form's. */
  server?: string;
}

/** Error summary entries in field order, followed by form-level problems. */
export function summaryItems<T extends FieldValues>(
  errors: FieldErrors<T>,
  fields: readonly FormField<T>[],
): SummaryItem[] {
  const items: SummaryItem[] = fields.flatMap(({ name, id, label }) => {
    const message = (
      errors as Record<string, { message?: unknown } | undefined>
    )[name]?.message;
    return typeof message === "string" && message
      ? [{ fieldId: id, label, message }]
      : [];
  });
  const formMessage = errors.root?.server?.message;
  if (formMessage) items.push({ message: formMessage });
  return items;
}

/** Field errors from a `validation_failed` problem, keyed by top-level field name. */
export function serverFieldErrors(
  error: unknown,
): { field: string; message: string }[] {
  return serverFieldErrorPaths(error).map(({ field, message }) => ({
    field: field.split(".")[0],
    message,
  }));
}

/** Field errors with their full paths, such as `manifest.records.0.lead.name`. */
export function serverFieldErrorPaths(
  error: unknown,
): { field: string; message: string }[] {
  if (!isApiProblemError(error)) return [];
  const entries = error.details.field_errors;
  if (!Array.isArray(entries)) return [];
  return entries.flatMap((entry: unknown) => {
    if (typeof entry !== "object" || entry === null) return [];
    const { field, message } = entry as { field?: unknown; message?: unknown };
    if (typeof field !== "string" || typeof message !== "string") return [];
    return [{ field: field.replace(/^body\./, ""), message }];
  });
}

/**
 * Shows server validation errors next to the matching fields. Errors for fields the
 * form does not have become one form-level message. Returns whether any were found.
 */
export function applyServerErrors<T extends FieldValues>(
  error: unknown,
  setError: UseFormSetError<T>,
  fields: readonly FormField<T>[],
): boolean {
  const found = serverFieldErrors(error);
  const other: string[] = [];
  for (const { field, message } of found) {
    const match = fields.find(({ name, server }) => (server ?? name) === field);
    if (match) {
      setError(match.name, { type: "server", message });
    } else {
      other.push(message);
    }
  }
  if (other.length > 0) {
    setError("root.server", { type: "server", message: other.join(" ") });
  }
  return found.length > 0;
}

/**
 * The error to show as a form-level problem notice. Validation failures that name
 * fields are shown in the error summary and beside the fields instead.
 */
export function formLevelError(error: unknown): unknown {
  return serverFieldErrors(error).length > 0 ? null : error;
}
