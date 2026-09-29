import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useRef, useState } from "react";

import { isApiProblemError } from "../../api/client";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field } from "../../ui/Field";
import { formLevelError, serverFieldErrors } from "../../ui/forms";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { Notice, ProblemNotice } from "../../ui/States";
import { When } from "../../ui/When";
import type { Me } from "../identity/api";
import {
  performTransition,
  type ResearchWork,
  researchWorkKeys,
  type Workflow,
} from "./api";
import { nextStep } from "./labels";

const COMMENT_MIN = 10;
const COMMENT_MAX = 2000;
// These answers mean the page is out of date: reload the workflow.
const STALE = new Set([
  "workflow_revision_changed",
  "workflow_transition_not_allowed",
  "workflow_action_not_permitted",
]);

function commentProblem(required: boolean, comment: string): string | null {
  const length = comment.trim().length;
  if (required && length < COMMENT_MIN) {
    return `Explain this step in at least ${COMMENT_MIN} characters.`;
  }
  if (length > COMMENT_MAX) {
    return "Keep the comment to 2,000 characters or fewer.";
  }
  return null;
}

function newKey(): string {
  return crypto.randomUUID();
}

/** The actions the viewer may take at the current stage, with a comment. */
function ActionForm({
  me,
  work,
  workflow,
}: {
  me: Me;
  work: ResearchWork;
  workflow: Workflow;
}) {
  const commentId = useId();
  const queryClient = useQueryClient();
  const [code, setCode] = useState(workflow.actions[0].code);
  const [comment, setComment] = useState("");
  const [clientProblem, setClientProblem] = useState<string | null>(null);
  const [focusKey, setFocusKey] = useState(0);
  // One key per intended action: a retry after a lost response reuses it.
  const attempt = useRef<string | null>(null);
  const action =
    workflow.actions.find((item) => item.code === code) ?? workflow.actions[0];
  const mutation = useMutation({
    mutationFn: () => {
      attempt.current ??= newKey();
      return performTransition(me.csrf_token, work.id, {
        action: action.code,
        workflowRevision: workflow.revision,
        comment,
        idempotencyKey: attempt.current,
      });
    },
    onSuccess: (next) => {
      attempt.current = null;
      setComment("");
      queryClient.setQueryData(researchWorkKeys.workflow(work.id), next);
      // The status may follow the workflow; the workflow itself is already current.
      void queryClient.invalidateQueries({
        queryKey: researchWorkKeys.detail(work.id),
        exact: true,
      });
      // Deliverable states follow the workflow.
      void queryClient.invalidateQueries({
        queryKey: [...researchWorkKeys.detail(work.id), "submissions"],
      });
    },
    onError: (error) => {
      if (!isApiProblemError(error)) return;
      // The server answered, so this attempt is settled.
      attempt.current = null;
      if (serverFieldErrors(error).length > 0) {
        setFocusKey((count) => count + 1);
      }
      if (STALE.has(error.code)) {
        void queryClient.invalidateQueries({
          queryKey: researchWorkKeys.workflow(work.id),
        });
      }
    },
  });

  const serverProblem = serverFieldErrors(mutation.error).find(
    (item) => item.field === "comment",
  )?.message;
  const problem = clientProblem ?? serverProblem ?? null;
  const label = action.comment_required
    ? "What needs to change"
    : "Comment (optional)";
  const length = comment.trim().length;

  function reset() {
    attempt.current = null;
    setClientProblem(null);
    mutation.reset();
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const found = commentProblem(action.comment_required, comment);
    setClientProblem(found);
    if (found) {
      setFocusKey((count) => count + 1);
      return;
    }
    mutation.mutate();
  }

  return (
    <form className="form work-step__form" noValidate onSubmit={submit}>
      <ErrorSummary
        action="continuing"
        items={problem ? [{ fieldId: commentId, label, message: problem }] : []}
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The step couldn't be recorded. Nothing was changed."
      />
      {workflow.actions.length > 1 ? (
        <SegmentedControl
          label="Action"
          value={action.code}
          options={workflow.actions.map((item) => ({
            value: item.code,
            label: item.label,
          }))}
          onValueChange={(next) => {
            setCode(next);
            reset();
          }}
        />
      ) : null}
      <Field
        id={commentId}
        label={label}
        hint={
          action.comment_required
            ? "Required. It is kept in the history, where everyone who can see this work reads it."
            : "It is kept in the history, where everyone who can see this work reads it."
        }
        error={problem ?? undefined}
        aside={
          <span className="num">{length.toLocaleString("en-GB")} of 2,000</span>
        }
      >
        <textarea
          className="input"
          rows={4}
          value={comment}
          onChange={(event) => {
            setComment(event.target.value);
            reset();
          }}
        />
      </Field>
      <p className="muted work-step__moves">
        Moves the work to {action.to_stage.name}.
      </p>
      <div className="form-actions">
        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          {mutation.isPending ? "Saving…" : action.label}
        </Button>
      </div>
    </form>
  );
}

/** The current stage, who acts next, and the viewer's actions. */
export function NextStepPanel({
  me,
  work,
  workflow,
}: {
  me: Me;
  work: ResearchWork;
  workflow: Workflow;
}) {
  const titleId = useId();
  const stage = workflow.current_stage;
  const step = nextStep(work, workflow, me.user.id);

  return (
    <section className="panel" aria-labelledby={titleId}>
      <div className="panel__head">
        <h2 id={titleId} className="panel__title">
          Next step
        </h2>
        <span className="panel__note">
          Stage {stage.sequence} of {workflow.stages.length}
        </span>
      </div>
      <div className="panel__body work-step">
        <p className="work-step__stage">
          <strong>{stage.name}</strong>
          {stage.entered_at ? (
            <span className="muted">
              {" "}
              · since <When value={stage.entered_at} />
            </span>
          ) : null}
        </p>
        {step.kind === "act" ? (
          <ActionForm
            key={workflow.revision}
            me={me}
            work={work}
            workflow={workflow}
          />
        ) : step.kind === "finished" ? (
          <p className="muted">
            This workflow is complete. It has no further steps.
          </p>
        ) : step.kind === "awaiting_assignment" ? (
          <Notice tone="info" title={`Awaiting assignment of ${step.role}.`}>
            No eligible {step.noun} is assigned, so this stage can't move on.
            The department coordinator assigns one under People.
          </Notice>
        ) : step.kind === "own_work" ? (
          <p className="muted">
            You can't review your own work. Another {step.role} must take this
            step.
          </p>
        ) : (
          <p className="muted">Waiting for {step.who}.</p>
        )}
      </div>
    </section>
  );
}
