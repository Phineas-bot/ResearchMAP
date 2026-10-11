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
import type { SemesterSummary } from "../semesters/api";
import { useSemesters } from "../semesters/filters";
import {
  changeSemester,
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
  const semesters = useSemesters(true);
  const mutation = useMutation({
    mutationFn: (values: ProposalFormValues) =>
      createProposal(me.csrf_token, values),
    onSuccess: openSaved,
  });
  const choices = semesters.data?.items ?? [];
  const preselected =
    choices.find((semester) => semester.default) ?? choices[0];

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
      {semesters.isPending ? <PageLoading label="Loading semesters…" /> : null}
      {semesters.isError ? (
        <ProblemNotice
          error={semesters.error}
          title="Semesters couldn't be loaded"
          fallback="A proposal needs a semester. Try again in a moment."
          onRetry={() => void semesters.refetch()}
        />
      ) : null}
      {semesters.isSuccess && !preselected ? (
        <Notice tone="info" title="No semester is open for proposals">
          A proposal needs a current or upcoming semester. Your research
          administrator adds semesters to each academic year.
        </Notice>
      ) : null}
      {preselected ? (
        <ProposalForm
          mode="create"
          initial={{
            research_type: "BSC_PROJECT",
            semester_id: preselected.id,
            title: "",
            abstract: "",
            keywords: [],
            methodology_summary: "",
          }}
          semesters={choices}
          submitLabel="Create draft"
          error={mutation.error}
          onSubmit={(values) => mutation.mutateAsync(values)}
          cancelTo="/proposals"
        />
      ) : null}
    </div>
  );
}

/** Saves the next immutable revision on top of the one being edited. */
export function EditProposalPage({ me }: { me: Me }) {
  const { proposalId = "" } = useParams();
  const proposal = useProposal(proposalId);
  const semesters = useSemesters(true);
  const openSaved = useOpenSaved();
  const mutation = useMutation({
    mutationFn: async ({
      semesterId,
      ...input
    }: Parameters<typeof saveRevision>[2] & { semesterId: string | null }) => {
      // The semester belongs to the proposal, not to a revision: change it first.
      if (semesterId) {
        await changeSemester(me.csrf_token, proposalId, semesterId);
      }
      return saveRevision(me.csrf_token, proposalId, input);
    },
    onSuccess: openSaved,
  });

  if (proposal.isPending || semesters.isPending) {
    return <PageLoading label="Loading proposal…" />;
  }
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
  // The proposal's own semester stays a choice even after it ends.
  const choices: SemesterSummary[] = [...(semesters.data?.items ?? [])];
  const own = data.semester;
  if (own && !choices.some((semester) => semester.id === own.id)) {
    choices.push(own);
  }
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
              semester_id: own?.id ?? "",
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
            semesters={choices}
            error={stale ? null : mutation.error}
            onSubmit={(values) =>
              mutation.mutateAsync({
                semesterId:
                  values.semester_id === own?.id ? null : values.semester_id,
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
