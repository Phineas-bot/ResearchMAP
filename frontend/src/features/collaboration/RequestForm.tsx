import { zodResolver } from "@hookform/resolvers/zod";
import { type ReactNode, useState } from "react";
import { useForm } from "react-hook-form";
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
import type { OutputRef, RequestContent } from "./api";
import { type RequestFormValues, requestSchema } from "./schema";

const FIELDS: readonly FormField<RequestFormValues>[] = [
  { name: "research_output_id", id: "request-output", label: "About" },
  { name: "summary", id: "request-summary", label: "Proposal" },
  { name: "plan", id: "request-plan", label: "Plan" },
  { name: "asks_for", id: "request-asks-for", label: "Asks for" },
];

/**
 * The three bounded fields of a request, with an optional output of the work. Server
 * field errors appear beside the matching fields.
 */
export function RequestForm({
  initial,
  outputs,
  submitLabel,
  error,
  onSubmit,
  cancelTo,
}: {
  initial: RequestContent;
  /** The work's recorded outputs; the field is shown only for a new request. */
  outputs: readonly OutputRef[] | null;
  submitLabel: ReactNode;
  error: unknown;
  onSubmit: (values: RequestFormValues) => Promise<unknown>;
  cancelTo: string;
}) {
  const [summaryFocus, setSummaryFocus] = useState(0);
  const form = useForm<RequestFormValues>({
    shouldFocusError: false,
    resolver: zodResolver(requestSchema),
    defaultValues: { ...initial, research_output_id: "" },
  });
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
    <form className="form request-form" noValidate onSubmit={submit}>
      <ErrorSummary
        action="sending"
        items={summaryItems(errors, FIELDS)}
        focusKey={summaryFocus}
      >
        Nothing was sent.
      </ErrorSummary>
      <ProblemNotice
        error={formLevelError(error)}
        fallback="The request couldn't be sent. Nothing was changed."
      />
      {outputs && outputs.length > 0 ? (
        <Field
          id="request-output"
          label="About"
          hint="Name one recorded output when your request is about it."
          error={errors.research_output_id?.message}
        >
          <SelectInput {...form.register("research_output_id")}>
            <option value="">The whole research work</option>
            {outputs.map((output) => (
              <option key={output.id} value={output.id}>
                {output.title}
              </option>
            ))}
          </SelectInput>
        </Field>
      ) : null}
      <Field
        id="request-summary"
        label="Proposal"
        hint="One line, for example “Continue your research as my final-year project”."
        error={errors.summary?.message}
      >
        <input className="input" {...form.register("summary")} />
      </Field>
      <Field
        id="request-plan"
        label="Plan"
        hint="What you would do. Up to 1,000 characters."
        error={errors.plan?.message}
      >
        <textarea
          className="input input--writing"
          rows={5}
          {...form.register("plan")}
        />
      </Field>
      <Field
        id="request-asks-for"
        label="Asks for"
        hint="What you need from the lead researcher, such as data, code or guidance."
        error={errors.asks_for?.message}
      >
        <textarea
          className="input input--writing"
          rows={3}
          {...form.register("asks_for")}
        />
      </Field>
      <div className="form-actions form-actions--sticky">
        <Button asChild variant="secondary">
          <Link to={cancelTo}>Cancel</Link>
        </Button>
        <Button type="submit" variant="primary" disabled={pending}>
          {pending ? "Sending…" : submitLabel}
        </Button>
      </div>
    </form>
  );
}
