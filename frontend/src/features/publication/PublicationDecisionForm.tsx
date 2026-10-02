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
import { SegmentedControl } from "../../ui/SegmentedControl";
import { Notice, ProblemNotice } from "../../ui/States";
import type { Me } from "../identity/api";
import {
  decidePublication,
  publicationKeys,
  type PublicationOutcome,
} from "./api";

const schema = z.object({
  outcome: z.enum(["APPROVED", "REJECTED"]),
  rationale: z
    .string()
    .trim()
    .min(10, "Explain the decision in at least 10 characters.")
    .max(2000, "Keep the rationale to 2,000 characters or fewer."),
});
type Values = z.infer<typeof schema>;

const ACTIONS: Record<PublicationOutcome, string> = {
  APPROVED: "Approve publication",
  REJECTED: "Reject publication",
};

export function PublicationDecisionForm({
  me,
  requestId,
}: {
  me: Me;
  requestId: string;
}) {
  const rationaleId = useId();
  const queryClient = useQueryClient();
  const attempt = useRef<string | null>(null);
  const [focusKey, setFocusKey] = useState(0);
  const [recorded, setRecorded] = useState(false);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    shouldFocusError: false,
    defaultValues: { outcome: "APPROVED", rationale: "" },
  });
  const fields = [
    { name: "rationale" as const, id: rationaleId, label: "Rationale" },
  ];
  const outcome = useWatch({ control: form.control, name: "outcome" });
  const rationale = useWatch({ control: form.control, name: "rationale" });
  const rationaleField = form.register("rationale");
  const mutation = useMutation({
    mutationFn: (values: Values) => {
      attempt.current ??= crypto.randomUUID();
      return decidePublication(me.csrf_token, requestId, attempt.current, {
        outcome: values.outcome,
        rationale: values.rationale.trim(),
      });
    },
    onSuccess: () => {
      attempt.current = null;
      setRecorded(true);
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

  function changed() {
    attempt.current = null;
    setRecorded(false);
    mutation.reset();
  }

  if (recorded) {
    return (
      <Notice
        tone="success"
        title="Publication decision recorded"
        role="status"
      >
        The terminal decision and its provenance are immutable. The queue has
        been updated.
      </Notice>
    );
  }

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
        action="recording the publication decision"
        items={summaryItems(form.formState.errors, fields)}
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The publication decision couldn't be recorded. Nothing was published."
      />
      <SegmentedControl
        label="Decision"
        value={outcome}
        options={[
          { value: "APPROVED", label: "Approve" },
          { value: "REJECTED", label: "Reject" },
        ]}
        onValueChange={(value) => {
          form.setValue("outcome", value, { shouldValidate: true });
          changed();
        }}
      />
      <Field
        id={rationaleId}
        label="Rationale"
        hint="Required. It stays with the immutable decision and is never copied into the public record."
        error={form.formState.errors.rationale?.message}
        aside={
          <span className="num">
            {rationale.trim().length.toLocaleString("en-GB")} of 2,000
          </span>
        }
      >
        <textarea
          className="input input--writing"
          rows={5}
          {...rationaleField}
          onChange={(event) => {
            void rationaleField.onChange(event);
            changed();
          }}
        />
      </Field>
      <Notice
        tone={outcome === "APPROVED" ? "warning" : "info"}
        title={
          outcome === "APPROVED"
            ? "Approval creates the public projection."
            : "Rejection creates no public projection."
        }
      >
        {outcome === "APPROVED"
          ? "Only the requested allowlisted fields and exact file intent are copied. This decision cannot be edited or deleted."
          : "The request and rejection remain internal evidence. This decision cannot be edited or deleted."}
      </Notice>
      <div className="form-actions">
        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          {mutation.isPending ? "Recording..." : ACTIONS[outcome]}
        </Button>
      </div>
    </form>
  );
}
