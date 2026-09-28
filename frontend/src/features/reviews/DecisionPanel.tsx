import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useState } from "react";
import { Link } from "react-router-dom";

import { isApiProblemError } from "../../api/client";
import { StatusBadge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field } from "../../ui/Field";
import { formLevelError, serverFieldErrors } from "../../ui/forms";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { ExactTime, Rev } from "../../ui/When";
import type { Me } from "../identity/api";
import {
  type DecisionOutcome,
  decisionKeys,
  type ProposalDecision,
  type ProposalDetail,
  proposalKeys,
  recordDecision,
} from "../proposals/api";
import { roleLabel } from "../proposals/roles";
import { useDecisions } from "../proposals/queries";

const RATIONALE_MIN = 10;
const RATIONALE_MAX = 2000;

const OUTCOMES: readonly { value: DecisionOutcome; label: string }[] = [
  { value: "approve", label: "Approve" },
  { value: "request_revision", label: "Request revision" },
  { value: "reject", label: "Reject" },
];

const GUIDANCE: Record<DecisionOutcome, { label: string; hint: string }> = {
  approve: {
    label: "Note for the researcher (optional)",
    hint: "Approving creates the research work from this revision. It can't be undone.",
  },
  request_revision: {
    label: "What should change",
    hint: "The researcher revises and resubmits. You keep seeing this revision until then.",
  },
  reject: {
    label: "Why it is rejected",
    hint: "Rejecting closes the proposal. It can't be undone.",
  },
};

function rationaleProblem(
  outcome: DecisionOutcome,
  rationale: string,
): string | null {
  const length = rationale.trim().length;
  if (outcome !== "approve" && length < RATIONALE_MIN) {
    return `Explain the decision in at least ${RATIONALE_MIN} characters.`;
  }
  if (length > RATIONALE_MAX) {
    return "Keep the rationale to 2,000 characters or fewer.";
  }
  return null;
}

/** A recorded decision, as a solid record of fact. */
function RecordedDecision({ decision }: { decision: ProposalDecision }) {
  return (
    <div className="decision-record">
      <p className="decision-record__head">
        <StatusBadge status={decision.next_status} />
        <span>
          <Rev n={decision.version_number} /> ·{" "}
          <ExactTime value={decision.decided_at} />
        </span>
      </p>
      <p className="muted">
        {decision.decided_by.display_name},{" "}
        {roleLabel(decision.decided_by_role)}
      </p>
      {decision.rationale ? (
        <blockquote className="decision-record__rationale">
          {decision.rationale}
        </blockquote>
      ) : null}
      {decision.research_work ? (
        <p>
          Research work created: “
          <Link to={`/research-works/${decision.research_work.id}`}>
            {decision.research_work.title}
          </Link>
          ”.
        </p>
      ) : null}
      {decision.decision === "request_revision" ? (
        <p className="muted">
          Waiting for the researcher to resubmit. Their new revisions stay
          private until then.
        </p>
      ) : null}
    </div>
  );
}

/**
 * The coordinator's decision on the submitted revision: approve, request revision or
 * reject, with the rationale the policy requires. Afterwards it shows the record.
 */
export function DecisionPanel({
  me,
  proposal,
}: {
  me: Me;
  proposal: ProposalDetail;
}) {
  const titleId = useId();
  const rationaleId = useId();
  const queryClient = useQueryClient();
  const decisions = useDecisions(proposal.id);
  const [outcome, setOutcome] = useState<DecisionOutcome>("approve");
  const [rationale, setRationale] = useState("");
  const [clientProblem, setClientProblem] = useState<string | null>(null);
  const [focusKey, setFocusKey] = useState(0);
  const revision = proposal.current_revision;
  const mutation = useMutation({
    mutationFn: () =>
      recordDecision(me.csrf_token, revision.id, outcome, rationale),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: proposalKeys.all });
      void queryClient.invalidateQueries({
        queryKey: decisionKeys.proposal(proposal.id),
      });
    },
    onError: (error) => {
      if (serverFieldErrors(error).length > 0) {
        setFocusKey((count) => count + 1);
      }
      if (
        isApiProblemError(error) &&
        (error.code === "proposal_already_decided" ||
          error.code === "revision_not_under_review")
      ) {
        void queryClient.invalidateQueries({ queryKey: proposalKeys.all });
        void queryClient.invalidateQueries({
          queryKey: decisionKeys.proposal(proposal.id),
        });
      }
    },
  });

  const heading = (
    <div className="panel__head">
      <h2 id={titleId} className="panel__title">
        Decision
      </h2>
      <span className="panel__note">
        On <Rev n={revision.version_number} />
      </span>
    </div>
  );

  if (proposal.status !== "submitted") {
    const recorded = decisions.data?.find(
      (item) => item.version_id === revision.id,
    );
    return (
      <section className="panel" aria-labelledby={titleId}>
        {heading}
        <div className="panel__body">
          {decisions.isPending ? (
            <Skeleton label="Loading the decision…" rows={1} />
          ) : decisions.isError ? (
            <ProblemNotice
              error={decisions.error}
              fallback="The decision couldn't be loaded."
              onRetry={() => void decisions.refetch()}
            />
          ) : recorded ? (
            <RecordedDecision decision={recorded} />
          ) : (
            <p className="muted">No decision is recorded on this revision.</p>
          )}
        </div>
      </section>
    );
  }

  const serverProblem = serverFieldErrors(mutation.error)[0]?.message ?? null;
  const problem = clientProblem ?? serverProblem;
  const guidance = GUIDANCE[outcome];
  const length = rationale.trim().length;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const found = rationaleProblem(outcome, rationale);
    setClientProblem(found);
    if (found) {
      setFocusKey((count) => count + 1);
      return;
    }
    mutation.mutate();
  }

  return (
    <section className="panel" aria-labelledby={titleId}>
      {heading}
      <form
        className="panel__body form decision-form"
        noValidate
        onSubmit={submit}
      >
        <ErrorSummary
          action="recording the decision"
          items={
            problem
              ? [
                  {
                    fieldId: rationaleId,
                    label: guidance.label,
                    message: problem,
                  },
                ]
              : []
          }
          focusKey={focusKey}
        />
        <ProblemNotice
          error={formLevelError(mutation.error)}
          fallback="The decision couldn't be recorded. Nothing was changed."
        />
        <SegmentedControl
          label="Decision"
          value={outcome}
          options={OUTCOMES}
          onValueChange={(next) => {
            setOutcome(next);
            setClientProblem(null);
            mutation.reset();
          }}
        />
        <Field
          id={rationaleId}
          label={guidance.label}
          hint={guidance.hint}
          error={problem ?? undefined}
          aside={
            <span className="num">
              {length.toLocaleString("en-GB")} of 2,000
            </span>
          }
        >
          <textarea
            className="input"
            rows={5}
            value={rationale}
            onChange={(event) => {
              setRationale(event.target.value);
              setClientProblem(null);
            }}
          />
        </Field>
        {outcome !== "request_revision" ? (
          <Notice tone="warning" title="This decision is final.">
            {outcome === "approve"
              ? "The researcher sees it on their proposal, and the research work is created."
              : "The researcher sees it on their proposal, and the proposal is closed."}
          </Notice>
        ) : null}
        <div className="form-actions">
          <Button type="submit" variant="primary" disabled={mutation.isPending}>
            {mutation.isPending ? (
              "Recording…"
            ) : outcome === "approve" ? (
              <span>
                Approve <Rev n={revision.version_number} />
              </span>
            ) : outcome === "reject" ? (
              <span>
                Reject <Rev n={revision.version_number} />
              </span>
            ) : (
              "Request revision"
            )}
          </Button>
        </div>
      </form>
    </section>
  );
}
