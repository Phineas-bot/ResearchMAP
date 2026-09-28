import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";

import { isApiProblemError } from "../../api/client";
import { Button } from "../../ui/Button";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { RevisionTrail } from "../../ui/RevisionTrail";
import { Notice, ProblemNotice } from "../../ui/States";
import { Rev } from "../../ui/When";
import type { Me } from "../identity/api";
import {
  createProposal,
  type ProposalDetail,
  proposalKeys,
  saveRevision,
} from "./api";
import { ProposalForm } from "./ProposalForm";
import {
  PageLoading,
  ProposalMeta,
  ProposalUnavailable,
} from "./ProposalParts";
import { trailOf, useProposal } from "./queries";
import type { ProposalFormValues } from "./schema";
import { visibilityOf } from "./visibility";

function useOpenSaved() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  return (proposal: ProposalDetail) => {
    queryClient.setQueryData(proposalKeys.detail(proposal.id), proposal);
    void queryClient.invalidateQueries({ queryKey: proposalKeys.list() });
    navigate(`/proposals/${proposal.id}`);
  };
}

export function NewProposalPage({ me }: { me: Me }) {
  const openSaved = useOpenSaved();
  const mutation = useMutation({
    mutationFn: (values: ProposalFormValues) =>
      createProposal(me.csrf_token, values),
    onSuccess: openSaved,
  });

  return (
    <div className="page">
      <PageHeader
        breadcrumb={[
          { label: "Proposals", to: "/proposals" },
          { label: "New proposal" },
        ]}
        title="New proposal"
        description="Every save keeps a revision you can go back to."
        meta={
          <span className="meta-item">
            <Icon name="lock" size={14} />
            <span>Only you can see a draft</span>
          </span>
        }
      />
      <ProposalForm
        mode="create"
        initial={{
          research_type: "BSC_PROJECT",
          title: "",
          abstract: "",
          keywords: [],
          methodology_summary: "",
        }}
        submitLabel="Create draft"
        error={mutation.error}
        onSubmit={(values) => mutation.mutateAsync(values)}
        cancelTo="/proposals"
      />
    </div>
  );
}

/** Saves the next immutable revision on top of the one being edited. */
export function EditProposalPage({ me }: { me: Me }) {
  const { proposalId = "" } = useParams();
  const proposal = useProposal(proposalId);
  const openSaved = useOpenSaved();
  const mutation = useMutation({
    mutationFn: (input: Parameters<typeof saveRevision>[2]) =>
      saveRevision(me.csrf_token, proposalId, input),
    onSuccess: openSaved,
  });

  if (proposal.isPending) return <PageLoading label="Loading proposal…" />;
  if (!proposal.data) return <ProposalUnavailable error={proposal.error} />;
  const data = proposal.data;
  if (data.status !== "draft" && data.status !== "revision_requested") {
    return (
      <div className="page">
        <PageHeader
          breadcrumb={[
            { label: "Proposals", to: "/proposals" },
            { label: data.title, to: `/proposals/${data.id}` },
            { label: "Edit" },
          ]}
          title={data.title}
          meta={<ProposalMeta proposal={data} />}
        />
        {data.status === "submitted" ? (
          <Notice tone="info" title="Submitted proposals can't be edited.">
            The submitted revision stays exactly as your coordinator received
            it.
          </Notice>
        ) : (
          <Notice tone="info" title="Decided proposals can't be edited.">
            This proposal has a final decision. Its revisions stay exactly as
            they were decided.
          </Notice>
        )}
        <p>
          <Link className="link-quiet" to={`/proposals/${data.id}`}>
            View the proposal
          </Link>
        </p>
      </div>
    );
  }
  const current = data.current_revision;
  const stale =
    isApiProblemError(mutation.error) &&
    mutation.error.code === "stale_revision";

  return (
    <div className="page">
      <PageHeader
        breadcrumb={[
          { label: "Proposals", to: "/proposals" },
          { label: data.title, to: `/proposals/${data.id}` },
          { label: "Edit" },
        ]}
        title={data.title}
        meta={<ProposalMeta proposal={data} editing />}
      />
      <div className="split">
        <div className="split__main">
          {stale ? (
            <ProblemNotice
              error={mutation.error}
              fallback="A newer revision was saved."
              action={
                <Button
                  variant="primary"
                  onClick={() => {
                    mutation.reset();
                    void proposal.refetch();
                  }}
                >
                  Load the latest revision
                </Button>
              }
            />
          ) : null}
          <ProposalForm
            key={data.current_version_number}
            mode="edit"
            initial={{
              research_type: data.research_type,
              title: current.title,
              abstract: current.abstract,
              keywords: current.keywords,
              methodology_summary: current.methodology_summary,
            }}
            submitLabel={
              <span>
                Save as <Rev n={data.current_version_number + 1} />
              </span>
            }
            error={stale ? null : mutation.error}
            onSubmit={(values) =>
              mutation.mutateAsync({
                base_version_number: data.current_version_number,
                title: values.title,
                abstract: values.abstract,
                keywords: values.keywords,
                methodology_summary: values.methodology_summary,
              })
            }
            cancelTo={`/proposals/${data.id}`}
          />
        </div>
        <div className="split__aside">
          <RevisionTrail
            revisions={trailOf(data)}
            currentNumber={data.current_version_number}
            visibility={visibilityOf(data.status).sentence}
            pendingFrom={data.current_version_number}
          />
        </div>
      </div>
    </div>
  );
}
