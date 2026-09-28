import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { isApiProblemError } from "../../api/client";
import { Button } from "../../ui/Button";
import { cx } from "../../ui/cx";
import { ErrorSummary, type SummaryItem } from "../../ui/ErrorSummary";
import { formLevelError, serverFieldErrors } from "../../ui/forms";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { Notice, ProblemNotice } from "../../ui/States";
import { Rev, When } from "../../ui/When";
import type { Me } from "../identity/api";
import { proposalKeys, type Revision, submitProposal } from "./api";
import {
  PageLoading,
  ProposalMeta,
  ProposalUnavailable,
} from "./ProposalParts";
import { useProposal } from "./queries";

/** The submission rules, in the words the API uses (docs/api/proposals.md). */
function completeness(revision: Revision) {
  return [
    {
      label: "Title",
      done: revision.title.trim() !== "",
      message: "Add a title before submitting.",
    },
    {
      label: "Abstract",
      done: revision.abstract.trim() !== "",
      message: "Add an abstract before submitting.",
    },
    {
      label: "At least one keyword",
      done: revision.keywords.some((keyword) => keyword.trim() !== ""),
      message: "Add at least one keyword before submitting.",
    },
    {
      label: "Methodology summary",
      done: revision.methodology_summary.trim() !== "",
      message: "Add a methodology summary before submitting.",
    },
  ];
}

/**
 * Review and submit: the exact revision that will be sent, whether it is complete,
 * and who will see it. Submission freezes the revision, so this page says so first.
 */
export function SubmitProposalPage({ me }: { me: Me }) {
  const { proposalId = "" } = useParams();
  const checksId = useId();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const proposal = useProposal(proposalId);
  const [summaryFocus, setSummaryFocus] = useState(0);
  const [missing, setMissing] = useState<SummaryItem[]>([]);
  const mutation = useMutation({
    mutationFn: (baseVersionNumber: number) =>
      submitProposal(me.csrf_token, proposalId, baseVersionNumber),
    onSuccess: (updated) => {
      queryClient.setQueryData(proposalKeys.detail(updated.id), updated);
      void queryClient.invalidateQueries({ queryKey: proposalKeys.list() });
      navigate(`/proposals/${updated.id}`);
    },
    onError: (error) => {
      if (
        isApiProblemError(error) &&
        error.code === "proposal_already_submitted"
      ) {
        void proposal.refetch();
      }
      if (serverFieldErrors(error).length > 0) {
        setSummaryFocus((count) => count + 1);
      }
    },
  });

  if (proposal.isPending) return <PageLoading label="Loading proposal…" />;
  if (!proposal.data) return <ProposalUnavailable error={proposal.error} />;
  const data = proposal.data;
  const resubmitting = data.status === "revision_requested";
  const heading = resubmitting ? "Resubmit for review" : "Submit for review";
  const breadcrumb = [
    { label: "Proposals", to: "/proposals" },
    { label: data.title, to: `/proposals/${data.id}` },
    { label: resubmitting ? "Resubmit" : "Submit" },
  ];

  if (
    resubmitting &&
    data.current_version_number === data.submitted_version_number
  ) {
    return (
      <div className="page">
        <PageHeader
          breadcrumb={breadcrumb}
          title={heading}
          meta={<ProposalMeta proposal={data} />}
        />
        <Notice tone="info" title="Save your changes first.">
          Your coordinator already reviewed{" "}
          <Rev n={data.current_version_number} />. Save a new revision that
          addresses their feedback, then resubmit it.
        </Notice>
        <p>
          <Link className="link-quiet" to={`/proposals/${data.id}/edit`}>
            Edit the proposal
          </Link>
        </p>
      </div>
    );
  }

  if (data.status !== "draft" && !resubmitting) {
    return (
      <div className="page">
        <PageHeader
          breadcrumb={breadcrumb}
          title="Submit for review"
          meta={<ProposalMeta proposal={data} />}
        />
        <Notice tone="info" title="This proposal was already submitted.">
          Submitted revisions can't be changed or submitted again.
        </Notice>
        <p>
          <Link className="link-quiet" to={`/proposals/${data.id}`}>
            View the proposal
          </Link>
        </p>
      </div>
    );
  }

  const checks = completeness(data.current_revision);
  const stale =
    isApiProblemError(mutation.error) &&
    mutation.error.code === "stale_revision";
  const summary =
    missing.length > 0
      ? missing
      : serverFieldErrors(mutation.error).map(({ message }) => ({ message }));

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const incomplete = checks
      .filter((check) => !check.done)
      .map((check) => ({ message: check.message }));
    setMissing(incomplete);
    if (incomplete.length > 0) {
      setSummaryFocus((count) => count + 1);
      return;
    }
    mutation.mutate(data.current_version_number);
  }

  return (
    <div className="page">
      <PageHeader
        breadcrumb={breadcrumb}
        title={heading}
        description="Check what will be sent. Your department coordinator reviews it next."
        meta={<ProposalMeta proposal={data} />}
      />
      <form className="form submit-proposal" noValidate onSubmit={submit}>
        <ErrorSummary
          action="submitting"
          items={summary}
          focusKey={summaryFocus}
        >
          Nothing was submitted.{" "}
          <Link to={`/proposals/${data.id}/edit`}>Edit the draft</Link> to add
          what is missing.
        </ErrorSummary>
        <ProblemNotice
          error={stale ? mutation.error : formLevelError(mutation.error)}
          fallback="The proposal could not be submitted."
          action={
            stale ? (
              <Button
                variant="primary"
                onClick={() => {
                  mutation.reset();
                  void proposal.refetch();
                }}
              >
                Load the latest revision
              </Button>
            ) : undefined
          }
        />
        <section className="section" aria-labelledby={checksId}>
          <h2 id={checksId} className="section__title">
            What will be sent
          </h2>
          <p className="muted">
            <Rev n={data.current_version_number} />, saved{" "}
            <When value={data.updated_at} />, will be sent exactly as saved.
          </p>
          <ul className="checklist">
            {checks.map((check) => (
              <li
                key={check.label}
                className={cx(!check.done && "checklist__missing")}
              >
                <Icon name={check.done ? "check" : "alert"} size={18} />
                <span>{check.label}</span>
                <span className="checklist__state">
                  {check.done ? "Added" : "Missing"}
                </span>
              </li>
            ))}
          </ul>
        </section>
        <Notice tone="info" title="Who will see it">
          The {data.department.name} department coordinator can read{" "}
          <Rev n={data.current_version_number} />. After you submit, you can't
          edit or withdraw it.
        </Notice>
        <div className="form-actions form-actions--sticky">
          <Button asChild variant="secondary">
            <Link to={`/proposals/${data.id}`}>Cancel</Link>
          </Button>
          <Button type="submit" variant="primary" disabled={mutation.isPending}>
            {mutation.isPending ? (
              "Submitting…"
            ) : (
              <span>
                {resubmitting ? "Resubmit" : "Submit"}{" "}
                <Rev n={data.current_version_number} /> for review
              </span>
            )}
          </Button>
        </div>
      </form>
    </div>
  );
}
