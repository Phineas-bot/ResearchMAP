import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useRef, useState } from "react";

import { isApiProblemError } from "../../api/client";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field } from "../../ui/Field";
import { formLevelError, serverFieldErrors } from "../../ui/forms";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { ProblemNotice } from "../../ui/States";
import type { Me } from "../identity/api";
import {
  decideCandidate,
  type DecisionKind,
  type MetadataCandidate,
  metadataKeys,
} from "./api";
import { FIELD_LABELS, splitKeywords } from "./labels";

const RATIONALE_MIN = 10;
const RATIONALE_MAX = 2000;
const LIMITS = { TITLE: 300, ABSTRACT: 5000 } as const;
const KEYWORDS_MAX = 20;

const SUBMIT_LABELS: Record<DecisionKind, string> = {
  ACCEPT: "Accept suggestion",
  CORRECT: "Save correction",
  REJECT: "Reject suggestion",
};

function initialValue(candidate: MetadataCandidate): string {
  if (candidate.field === "KEYWORDS") {
    return (candidate.normalized_keywords ?? []).join(", ");
  }
  return candidate.extracted_value ?? "";
}

/**
 * Accept, correct or reject one suggestion, laid out like the Decision panel. The key
 * makes a retry after a lost response safe.
 */
export function MetadataDecisionForm({
  me,
  workId,
  candidate,
  suggestion = null,
  onDone,
}: {
  me: Me;
  workId: string;
  candidate: MetadataCandidate;
  /** A cited AI suggestion for this field (RM-081). The person still decides. */
  suggestion?: { reportId: string; value: string } | null;
  onDone: () => void;
}) {
  const valueId = useId();
  const rationaleId = useId();
  const queryClient = useQueryClient();
  const found = candidate.outcome === "FOUND";
  const [decision, setDecision] = useState<DecisionKind>(
    found ? "ACCEPT" : "CORRECT",
  );
  const [value, setValue] = useState(() => initialValue(candidate));
  const [rationale, setRationale] = useState("");
  const [problems, setProblems] = useState<Record<string, string>>({});
  const [focusKey, setFocusKey] = useState(0);
  const attempt = useRef<string | null>(null);
  const keywords = candidate.field === "KEYWORDS";
  const fieldLabel = FIELD_LABELS[candidate.field].toLowerCase();

  const mutation = useMutation({
    mutationFn: () => {
      attempt.current ??= crypto.randomUUID();
      return decideCandidate(me.csrf_token, candidate.id, {
        decision,
        correctedValue:
          decision === "CORRECT" && !keywords ? value.trim() : null,
        correctedKeywords:
          decision === "CORRECT" && keywords ? splitKeywords(value) : null,
        rationale,
        idempotencyKey: attempt.current,
      });
    },
    onSuccess: () => {
      attempt.current = null;
      void queryClient.invalidateQueries({
        queryKey: metadataKeys.work(workId),
      });
      onDone();
    },
    onError: (error) => {
      if (!isApiProblemError(error)) return;
      attempt.current = null;
      const fields = serverFieldErrors(error);
      if (fields.length > 0) {
        setProblems(
          Object.fromEntries(
            fields.map((item) => [
              item.field === "corrected_keywords"
                ? "corrected_value"
                : item.field,
              item.message,
            ]),
          ),
        );
        setFocusKey((count) => count + 1);
      }
    },
  });

  function changed() {
    attempt.current = null;
    setProblems({});
    mutation.reset();
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const issues: Record<string, string> = {};
    if (decision === "CORRECT") {
      if (keywords) {
        const list = splitKeywords(value);
        if (list.length === 0)
          issues.corrected_value = "Enter at least one keyword.";
        else if (list.length > KEYWORDS_MAX) {
          issues.corrected_value = `Keep to ${KEYWORDS_MAX} keywords or fewer.`;
        }
      } else if (!value.trim()) {
        issues.corrected_value = `Enter the corrected ${fieldLabel}.`;
      } else if (
        value.trim().length > LIMITS[candidate.field as "TITLE" | "ABSTRACT"]
      ) {
        issues.corrected_value = `Keep it to ${LIMITS[
          candidate.field as "TITLE" | "ABSTRACT"
        ].toLocaleString("en-GB")} characters or fewer.`;
      }
    }
    const length = rationale.trim().length;
    if (decision === "REJECT" && length < RATIONALE_MIN) {
      issues.rationale = `Explain the rejection in at least ${RATIONALE_MIN} characters.`;
    } else if (length > RATIONALE_MAX) {
      issues.rationale = "Keep the rationale to 2,000 characters or fewer.";
    }
    setProblems(issues);
    if (Object.keys(issues).length > 0) {
      setFocusKey((count) => count + 1);
      return;
    }
    mutation.mutate();
  }

  const valueLabel = keywords
    ? "Corrected keywords"
    : `Corrected ${fieldLabel}`;
  const rationaleLabel =
    decision === "REJECT" ? "Why it is rejected" : "Note (optional)";
  const summary = [
    problems.corrected_value
      ? {
          fieldId: valueId,
          label: valueLabel,
          message: problems.corrected_value,
        }
      : null,
    problems.rationale
      ? {
          fieldId: rationaleId,
          label: rationaleLabel,
          message: problems.rationale,
        }
      : null,
  ].filter((item) => item !== null);

  return (
    <form className="form metadata-decision" noValidate onSubmit={submit}>
      <ErrorSummary
        action="recording the decision"
        items={summary}
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The decision couldn't be recorded. Nothing was changed."
      />
      <SegmentedControl
        label="Decision"
        value={decision}
        options={[
          ...(found ? [{ value: "ACCEPT" as const, label: "Accept" }] : []),
          { value: "CORRECT" as const, label: "Correct" },
          { value: "REJECT" as const, label: "Reject" },
        ]}
        onValueChange={(next) => {
          setDecision(next);
          changed();
        }}
      />
      {suggestion ? (
        <p className="metadata-decision__suggestion">
          <Button
            variant="advisory"
            size="sm"
            onClick={() => {
              setDecision("CORRECT");
              setValue(suggestion.value);
              if (!rationale.trim()) {
                setRationale(
                  `Corrected using AI assistance report ${suggestion.reportId}.`,
                );
              }
              changed();
            }}
          >
            Use AI suggestion
          </Button>
          <span className="muted">
            Copies the cited AI suggestion into the correction. Check it before
            saving; nothing is recorded until you do.
          </span>
        </p>
      ) : null}
      {decision === "CORRECT" ? (
        <Field
          id={valueId}
          label={valueLabel}
          hint={
            keywords
              ? "Separate keywords with commas or semicolons. The suggestion stays on record."
              : "The suggestion stays on record beside your correction."
          }
          error={problems.corrected_value}
        >
          {candidate.field === "ABSTRACT" ? (
            <textarea
              className="input"
              rows={6}
              value={value}
              onChange={(event) => {
                setValue(event.target.value);
                changed();
              }}
            />
          ) : (
            <input
              className="input"
              value={value}
              onChange={(event) => {
                setValue(event.target.value);
                changed();
              }}
            />
          )}
        </Field>
      ) : null}
      <Field
        id={rationaleId}
        label={rationaleLabel}
        hint={
          decision === "REJECT"
            ? "Required. It stays with the suggestion as provenance."
            : "It stays with the decision as provenance."
        }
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
            changed();
          }}
        />
      </Field>
      <div className="form-actions">
        <Button variant="secondary" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          {mutation.isPending ? "Saving…" : SUBMIT_LABELS[decision]}
        </Button>
      </div>
    </form>
  );
}
