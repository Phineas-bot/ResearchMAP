import { zodResolver } from "@hookform/resolvers/zod";
import { type ReactNode, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link } from "react-router-dom";

import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field, SelectInput } from "../../ui/Field";
import {
  applyServerErrors,
  type FormField,
  formLevelError,
  summaryItems,
} from "../../ui/forms";
import { ProblemNotice } from "../../ui/States";
import { semesterLabel, type SemesterSummary } from "../semesters/api";
import { RESEARCH_TYPE_LABELS, type ResearchType } from "./api";
import {
  MAX_KEYWORDS,
  parseKeywords,
  type ProposalFormInput,
  type ProposalFormValues,
  proposalSchema,
} from "./schema";

const FIELDS: readonly FormField<ProposalFormInput>[] = [
  {
    name: "research_type",
    id: "proposal-research-type",
    label: "Research type",
  },
  { name: "semester_id", id: "proposal-semester", label: "Semester" },
  { name: "title", id: "proposal-title", label: "Title" },
  { name: "abstract", id: "proposal-abstract", label: "Abstract" },
  { name: "keywords", id: "proposal-keywords", label: "Keywords" },
  {
    name: "methodology_summary",
    id: "proposal-methodology",
    label: "Methodology summary",
  },
];

export interface ProposalContent {
  research_type: ResearchType;
  semester_id: string;
  title: string;
  abstract: string;
  keywords: string[];
  methodology_summary: string;
}

/**
 * Proposal fields with client validation, an error summary and server field
 * errors shown beside the matching fields. The research type is chosen once,
 * when the draft is created; the semester can change while the proposal is editable.
 */
export function ProposalForm({
  mode,
  initial,
  submitLabel,
  error,
  onSubmit,
  cancelTo,
  semesters,
}: {
  mode: "create" | "edit";
  initial: ProposalContent;
  /** The semesters to choose from: current and upcoming, and the proposal's own. */
  semesters: readonly SemesterSummary[];
  submitLabel: ReactNode;
  /** The latest save failure, for failures that are not about a field. */
  error: unknown;
  onSubmit: (values: ProposalFormValues) => Promise<unknown>;
  cancelTo: string;
}) {
  const [summaryFocus, setSummaryFocus] = useState(0);
  const form = useForm<ProposalFormInput, unknown, ProposalFormValues>({
    // The error summary takes focus instead of the first invalid field.
    shouldFocusError: false,
    resolver: zodResolver(proposalSchema),
    defaultValues: { ...initial, keywords: initial.keywords.join(", ") },
  });
  const keywords = useWatch({ control: form.control, name: "keywords" });
  const errors = form.formState.errors;
  const pending = form.formState.isSubmitting;

  const submit = form.handleSubmit(
    async (values) => {
      try {
        await onSubmit(values);
      } catch (failure) {
        if (applyServerErrors(failure, form.setError, FIELDS)) {
          setSummaryFocus((count) => count + 1);
        }
      }
    },
    () => setSummaryFocus((count) => count + 1),
  );

  return (
    <form className="form proposal-form" noValidate onSubmit={submit}>
      <ErrorSummary
        action="saving"
        items={summaryItems(errors, FIELDS)}
        focusKey={summaryFocus}
      >
        {mode === "edit"
          ? "Nothing was saved. Earlier revisions are unchanged."
          : "Nothing was saved."}
      </ErrorSummary>
      <ProblemNotice
        error={formLevelError(error)}
        fallback="The proposal could not be saved."
      />
      {mode === "create" ? (
        <Field
          id="proposal-research-type"
          label="Research type"
          error={errors.research_type?.message}
        >
          <SelectInput {...form.register("research_type")}>
            {Object.entries(RESEARCH_TYPE_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </SelectInput>
        </Field>
      ) : null}
      <Field
        id="proposal-semester"
        label="Semester"
        hint="When the work is carried out. You can change it until the proposal is approved."
        error={errors.semester_id?.message}
      >
        <SelectInput {...form.register("semester_id")}>
          {initial.semester_id === "" ? (
            <option value="">Choose a semester</option>
          ) : null}
          {semesters.map((semester) => (
            <option key={semester.id} value={semester.id}>
              {semesterLabel(semester)}
            </option>
          ))}
        </SelectInput>
      </Field>
      <Field id="proposal-title" label="Title" error={errors.title?.message}>
        <input className="input" {...form.register("title")} />
      </Field>
      <Field
        id="proposal-abstract"
        label="Abstract"
        error={errors.abstract?.message}
      >
        <textarea
          className="input input--writing"
          rows={6}
          {...form.register("abstract")}
        />
      </Field>
      <Field
        id="proposal-keywords"
        label="Keywords"
        hint="Separate keywords with commas. Up to 10 unique keywords."
        aside={`${parseKeywords(keywords ?? "").length} of ${MAX_KEYWORDS}`}
        error={errors.keywords?.message}
      >
        <input className="input" {...form.register("keywords")} />
      </Field>
      <Field
        id="proposal-methodology"
        label="Methodology summary"
        error={errors.methodology_summary?.message}
      >
        <textarea
          className="input input--writing"
          rows={6}
          {...form.register("methodology_summary")}
        />
      </Field>
      <div className="form-actions form-actions--sticky">
        <Button asChild variant="secondary">
          <Link to={cancelTo}>Cancel</Link>
        </Button>
        <Button type="submit" variant="primary" disabled={pending}>
          {pending ? "Saving…" : submitLabel}
        </Button>
      </div>
    </form>
  );
}
