import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { type FieldValues, type Path, useForm } from "react-hook-form";
import type { z } from "zod";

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

/**
 * One inline form: fields, a focused error summary, server problems and a submit
 * button. `submit` returns the request; the reference data is refreshed after it.
 */
export function InlineForm<T extends FieldValues>({
  label,
  action,
  submitLabel,
  schema,
  defaults,
  fields,
  submit,
  onDone,
}: {
  label: string;
  action: string;
  submitLabel: string;
  schema: z.ZodType<T, T>;
  defaults: T;
  fields: readonly {
    name: Path<T>;
    label: string;
    hint?: string;
    type?: "text" | "date";
    /** A choice from a short list instead of typed text. */
    options?: readonly { value: string; label: string }[];
  }[];
  submit: (values: T) => Promise<unknown>;
  onDone?: () => void;
}) {
  const baseId = useId();
  const queryClient = useQueryClient();
  const [summaryFocus, setSummaryFocus] = useState(0);
  const form = useForm<T>({
    shouldFocusError: false,
    resolver: zodResolver(schema),
    defaultValues: defaults as never,
  });
  const formFields: readonly FormField<T>[] = fields.map((item) => ({
    name: item.name,
    id: `${baseId}-${item.name}`,
    label: item.label,
  }));
  const mutation = useMutation({
    mutationFn: submit,
    onSuccess: () => {
      form.reset(defaults as never);
      // Departments and terms appear on several screens; refresh them all.
      void queryClient.invalidateQueries();
      onDone?.();
    },
    onError: (error) => {
      if (applyServerErrors(error, form.setError, formFields)) {
        setSummaryFocus((count) => count + 1);
      }
    },
  });
  const errors = form.formState.errors;
  const onSubmit = form.handleSubmit(
    (values) => mutation.mutate(values),
    () => setSummaryFocus((count) => count + 1),
  );

  return (
    <form
      className="form grant__form"
      noValidate
      onSubmit={onSubmit}
      aria-label={label}
    >
      <ErrorSummary
        action={action}
        items={summaryItems(errors, formFields)}
        focusKey={summaryFocus}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The change could not be saved."
      />
      {fields.map((item) => {
        const id = `${baseId}-${item.name}`;
        const message = errors[item.name]?.message;
        return (
          <Field
            key={item.name}
            id={id}
            label={item.label}
            hint={item.hint}
            error={typeof message === "string" ? message : undefined}
          >
            {item.options ? (
              <SelectInput {...form.register(item.name)}>
                {item.options.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </SelectInput>
            ) : (
              <input
                className="input"
                type={item.type ?? "text"}
                autoComplete="off"
                {...form.register(item.name)}
              />
            )}
          </Field>
        );
      })}
      <div>
        <Button
          type="submit"
          variant="secondary"
          size="sm"
          disabled={mutation.isPending}
        >
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}
