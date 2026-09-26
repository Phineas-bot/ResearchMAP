import { type FormEvent, useState } from "react";

import { isApiProblemError } from "../../api/client";
import { ProblemNotice } from "../identity/ProblemNotice";
import {
  RESEARCH_TYPE_LABELS,
  type ResearchType,
  type RevisionContent,
} from "./api";
import { validateRevision, type FieldErrors } from "./validation";

export interface ProposalFormValues extends RevisionContent {
  research_type: ResearchType;
}

function serverFieldErrors(error: unknown): string[] {
  if (!isApiProblemError(error)) return [];
  const fieldErrors = error.details.field_errors;
  if (!Array.isArray(fieldErrors)) return [];
  return fieldErrors.map((item: unknown) => {
    const entry = item as { field?: string; message?: string };
    return `${String(entry.field ?? "").replace(/^body\./, "")}: ${entry.message ?? ""}`;
  });
}

export function ProposalForm({
  initial,
  allowTypeChange,
  submitLabel,
  pending,
  error,
  onSubmit,
}: {
  initial: ProposalFormValues;
  allowTypeChange: boolean;
  submitLabel: string;
  pending: boolean;
  error: unknown;
  onSubmit: (values: ProposalFormValues) => void;
}) {
  const [title, setTitle] = useState(initial.title);
  const [researchType, setResearchType] = useState(initial.research_type);
  const [abstract, setAbstract] = useState(initial.abstract);
  const [keywords, setKeywords] = useState(initial.keywords.join(", "));
  const [methodology, setMethodology] = useState(initial.methodology_summary);
  const [errors, setErrors] = useState<FieldErrors>({});

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values: ProposalFormValues = {
      research_type: researchType,
      title: title.trim(),
      abstract: abstract.trim(),
      keywords: keywords
        .split(",")
        .map((keyword) => keyword.trim())
        .filter(Boolean),
      methodology_summary: methodology.trim(),
    };
    const found = validateRevision(values);
    setErrors(found);
    if (Object.keys(found).length === 0) onSubmit(values);
  }

  const serverErrors = serverFieldErrors(error);

  return (
    <form className="form" onSubmit={submit} noValidate>
      <label>
        Title
        <input
          value={title}
          maxLength={300}
          aria-invalid={Boolean(errors.title)}
          aria-describedby={errors.title ? "title-error" : undefined}
          onChange={(event) => setTitle(event.target.value)}
        />
      </label>
      {errors.title ? (
        <p id="title-error" className="field-error">
          {errors.title}
        </p>
      ) : null}
      <label>
        Research type
        <select
          value={researchType}
          disabled={!allowTypeChange}
          onChange={(event) =>
            setResearchType(event.target.value as ResearchType)
          }
        >
          {Object.entries(RESEARCH_TYPE_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label>
        Abstract
        <textarea
          rows={6}
          maxLength={5000}
          value={abstract}
          onChange={(event) => setAbstract(event.target.value)}
        />
      </label>
      <label>
        Keywords
        <input
          value={keywords}
          aria-invalid={Boolean(errors.keywords)}
          aria-describedby="keywords-hint"
          onChange={(event) => setKeywords(event.target.value)}
        />
      </label>
      <p id="keywords-hint" className="hint">
        Separate keywords with commas. Up to 10 unique keywords.
      </p>
      {errors.keywords ? (
        <p className="field-error">{errors.keywords}</p>
      ) : null}
      <label>
        Methodology summary
        <textarea
          rows={5}
          maxLength={5000}
          value={methodology}
          onChange={(event) => setMethodology(event.target.value)}
        />
      </label>
      <ProblemNotice
        error={error}
        fallback="The proposal could not be saved."
      />
      {serverErrors.length > 0 ? (
        <ul className="field-error" aria-label="Server validation errors">
          {serverErrors.map((message) => (
            <li key={message}>{message}</li>
          ))}
        </ul>
      ) : null}
      <button type="submit" disabled={pending}>
        {pending ? "Saving…" : submitLabel}
      </button>
    </form>
  );
}
