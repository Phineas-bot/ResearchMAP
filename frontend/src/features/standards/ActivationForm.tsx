import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useState } from "react";

import { Button } from "../../ui/Button";
import { ErrorSummary, type SummaryItem } from "../../ui/ErrorSummary";
import { Field } from "../../ui/Field";
import { formLevelError } from "../../ui/forms";
import { ProblemNotice } from "../../ui/States";
import type { Me } from "../identity/api";
import { activateStandard, standardKeys } from "./api";
import { utcFromLocalInput } from "./labels";

const RATIONALE_MIN = 10;
const RATIONALE_MAX = 2000;

/** Activation is append-only: the version applies from a future UTC time onwards. */
export function ActivationForm({
  me,
  facultyId,
  versionId,
  onDone,
}: {
  me: Me;
  facultyId: string;
  versionId: string;
  onDone: () => void;
}) {
  const timeId = useId();
  const rationaleId = useId();
  const queryClient = useQueryClient();
  const [effective, setEffective] = useState("");
  const [rationale, setRationale] = useState("");
  const [problems, setProblems] = useState<{
    effective?: string;
    rationale?: string;
  }>({});
  const [focusKey, setFocusKey] = useState(0);

  const mutation = useMutation({
    mutationFn: (effectiveAt: Date) =>
      activateStandard(me.csrf_token, versionId, {
        effective_at: effectiveAt.toISOString(),
        rationale: rationale.trim(),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: standardKeys.list(facultyId),
      });
      onDone();
    },
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const issues: typeof problems = {};
    const effectiveAt = utcFromLocalInput(effective);
    if (effectiveAt === null) {
      issues.effective = "Enter the date and time the standard applies from.";
    } else if (effectiveAt.getTime() <= Date.now()) {
      issues.effective =
        "Choose a time in the future. Activation can't be backdated.";
    }
    const length = rationale.trim().length;
    if (length < RATIONALE_MIN) {
      issues.rationale = `Explain the activation in at least ${RATIONALE_MIN} characters.`;
    } else if (length > RATIONALE_MAX) {
      issues.rationale = "Keep the rationale to 2,000 characters or fewer.";
    }
    setProblems(issues);
    if (effectiveAt === null || Object.keys(issues).length > 0) {
      setFocusKey((count) => count + 1);
      return;
    }
    mutation.mutate(effectiveAt);
  }

  const summary: SummaryItem[] = [
    problems.effective
      ? {
          fieldId: timeId,
          label: "Applies from (UTC)",
          message: problems.effective,
        }
      : null,
    problems.rationale
      ? {
          fieldId: rationaleId,
          label: "Rationale",
          message: problems.rationale,
        }
      : null,
  ].filter((item) => item !== null);

  return (
    <form className="form standard-activation" noValidate onSubmit={submit}>
      <ErrorSummary
        action="activating the standard"
        items={summary}
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The standard couldn't be activated. Nothing was changed."
      />
      <Field
        id={timeId}
        label="Applies from (UTC)"
        hint="Enter the time in UTC. It must be later than every earlier activation of this standard."
        error={problems.effective}
      >
        <input
          className="input"
          type="datetime-local"
          value={effective}
          onChange={(event) => {
            setEffective(event.target.value);
            setProblems({});
            mutation.reset();
          }}
        />
      </Field>
      <Field
        id={rationaleId}
        label="Rationale"
        hint="Kept with the activation history and the audit record."
        error={problems.rationale}
        aside={
          <span className="num">
            {rationale.trim().length.toLocaleString("en-GB")} of 2,000
          </span>
        }
      >
        <textarea
          className="input"
          rows={3}
          value={rationale}
          onChange={(event) => {
            setRationale(event.target.value);
            setProblems({});
            mutation.reset();
          }}
        />
      </Field>
      <div className="form-actions">
        <Button variant="secondary" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          {mutation.isPending ? "Activating…" : "Activate"}
        </Button>
      </div>
    </form>
  );
}
