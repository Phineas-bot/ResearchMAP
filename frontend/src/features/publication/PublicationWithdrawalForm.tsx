import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field } from "../../ui/Field";
import {
  applyServerErrors,
  formLevelError,
  summaryItems,
} from "../../ui/forms";
import { Notice, ProblemNotice } from "../../ui/States";
import type { Me } from "../identity/api";
import { publicationKeys, withdrawPublication } from "./api";

const schema = z.object({
  rationale: z
    .string()
    .trim()
    .min(10, "Explain the withdrawal in at least 10 characters.")
    .max(2000, "Keep the rationale to 2,000 characters or fewer."),
});
type Values = z.infer<typeof schema>;

/** RM-071: a Faculty Administrator / Dean removes an approved record from public access. */
export function PublicationWithdrawalForm({
  me,
  requestId,
  recordId,
}: {
  me: Me;
  requestId: string;
  recordId: string;
}) {
  const rationaleId = useId();
  const queryClient = useQueryClient();
  const attempt = useRef<string | null>(null);
  const [focusKey, setFocusKey] = useState(0);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    shouldFocusError: false,
    defaultValues: { rationale: "" },
  });
  const fields = [
    { name: "rationale" as const, id: rationaleId, label: "Rationale" },
  ];
  const rationale = useWatch({ control: form.control, name: "rationale" });
  const rationaleField = form.register("rationale");
  const mutation = useMutation({
    mutationFn: (values: Values) => {
      attempt.current ??= crypto.randomUUID();
      return withdrawPublication(me.csrf_token, recordId, attempt.current, {
        rationale: values.rationale.trim(),
      });
    },
    onSuccess: () => {
      attempt.current = null;
      void queryClient.invalidateQueries({ queryKey: publicationKeys.all });
      void queryClient.invalidateQueries({
        queryKey: publicationKeys.detail(requestId),
      });
    },
    onError: (error) => {
      if (applyServerErrors(error, form.setError, fields)) {
        setFocusKey((value) => value + 1);
      }
    },
  });

  return (
    <form
      className="panel__body form publication-decision"
      noValidate
      onSubmit={form.handleSubmit(
        (values) => mutation.mutate(values),
        () => setFocusKey((value) => value + 1),
      )}
    >
      <ErrorSummary
        action="withdrawing the publication"
        items={summaryItems(form.formState.errors, fields)}
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The withdrawal couldn't be recorded. The record is still public."
      />
      <Field
        id={rationaleId}
        label="Rationale"
        hint="Required. It stays with the internal record and is never shown publicly."
        error={form.formState.errors.rationale?.message}
        aside={
          <span className="num">
            {rationale.trim().length.toLocaleString("en-GB")} of 2,000
          </span>
        }
      >
        <textarea
          className="input input--writing"
          rows={4}
          {...rationaleField}
          onChange={(event) => {
            void rationaleField.onChange(event);
            attempt.current = null;
            mutation.reset();
          }}
        />
      </Field>
      <Notice tone="warning" title="Withdrawal takes effect at once.">
        Public search, the public page and the file download stop immediately.
        The record, its decision and this withdrawal are kept as internal
        history and cannot be edited or deleted.
      </Notice>
      <div className="form-actions">
        <Button type="submit" variant="danger" disabled={mutation.isPending}>
          {mutation.isPending ? "Withdrawing..." : "Withdraw publication"}
        </Button>
      </div>
    </form>
  );
}
