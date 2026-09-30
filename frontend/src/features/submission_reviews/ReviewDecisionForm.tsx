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
import { recordReviewDecision, reviewKeys, type ReviewOutcome } from "./api";

const schema = z.object({
  outcome: z.enum(["APPROVE", "REQUEST_CORRECTIONS", "ESCALATE"]),
  rationale: z
    .string()
    .trim()
    .min(10, "Explain the decision in at least 10 characters.")
    .max(2000, "Keep the rationale to 2,000 characters or fewer."),
});
type Values = z.infer<typeof schema>;

const LABELS: Record<ReviewOutcome, string> = {
  APPROVE: "Approve",
  REQUEST_CORRECTIONS: "Request corrections",
  ESCALATE: "Escalate",
};

const ACTIONS: Record<ReviewOutcome, string> = {
  APPROVE: "Record approval",
  REQUEST_CORRECTIONS: "Request corrections",
  ESCALATE: "Escalate review",
};

export function ReviewDecisionForm({
  me,
  reviewId,
  workflowRevision,
  allowedOutcomes,
}: {
  me: Me;
  reviewId: string;
  workflowRevision: number;
  allowedOutcomes: ReviewOutcome[];
}) {
  const rationaleId = useId();
  const queryClient = useQueryClient();
  const attempt = useRef<string | null>(null);
  const [focusKey, setFocusKey] = useState(0);
  const [recorded, setRecorded] = useState(false);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    shouldFocusError: false,
    defaultValues: {
      outcome: allowedOutcomes[0] ?? "APPROVE",
      rationale: "",
    },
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
      return recordReviewDecision(me.csrf_token, reviewId, attempt.current, {
        outcome: values.outcome,
        rationale: values.rationale.trim(),
        workflow_revision: workflowRevision,
      });
    },
    onSuccess: () => {
      attempt.current = null;
      setRecorded(true);
      void queryClient.invalidateQueries({ queryKey: reviewKeys.all });
      void queryClient.invalidateQueries({
        queryKey: reviewKeys.detail(reviewId),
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
      <Notice tone="success" title="Decision recorded" role="status">
        The workflow and evidence snapshot were recorded together.
      </Notice>
    );
  }

  return (
    <form
      className="panel__body form review-decision"
      noValidate
      onSubmit={form.handleSubmit(
        (values) => mutation.mutate(values),
        () => setFocusKey((value) => value + 1),
      )}
    >
      <ErrorSummary
        action="recording the decision"
        items={summaryItems(form.formState.errors, fields)}
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The decision couldn't be recorded. Nothing was changed."
      />
      <SegmentedControl
        label="Decision"
        value={outcome}
        options={allowedOutcomes.map((value) => ({
          value,
          label: LABELS[value],
        }))}
        onValueChange={(value) => {
          form.setValue("outcome", value, { shouldValidate: true });
          changed();
        }}
      />
      <Field
        id={rationaleId}
        label="Rationale"
        hint="Required. It stays with the immutable decision and is not copied into notifications."
        error={form.formState.errors.rationale?.message}
        aside={
          <span className="num">
            {rationale.trim().length.toLocaleString("en-GB")} of 2,000
          </span>
        }
      >
        <textarea
          className="input"
          rows={5}
          {...rationaleField}
          onChange={(event) => {
            void rationaleField.onChange(event);
            changed();
          }}
        />
      </Field>
      {outcome === "ESCALATE" ? (
        <Notice tone="warning" title="The workflow stays at this review stage.">
          A Faculty Administrator or Dean must resolve the escalation.
        </Notice>
      ) : null}
      <div className="form-actions">
        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          {mutation.isPending ? "Recording…" : ACTIONS[outcome]}
        </Button>
      </div>
    </form>
  );
}
