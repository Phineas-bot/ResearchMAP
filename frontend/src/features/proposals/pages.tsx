import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";

import { isApiProblemError } from "../../api/client";
import type { Me } from "../identity/api";
import { ProblemNotice } from "../identity/ProblemNotice";
import {
  createProposal,
  getProposal,
  getRevision,
  listProposals,
  proposalKeys,
  RESEARCH_TYPE_LABELS,
  type Revision,
  saveRevision,
} from "./api";
import { ProposalForm } from "./ProposalForm";

function Loading({ label }: { label: string }) {
  return (
    <div className="notice notice--loading" role="status">
      <span className="spinner" aria-hidden="true" />
      {label}
    </div>
  );
}

function isNotFound(error: unknown): boolean {
  return isApiProblemError(error) && error.code === "not_found";
}

function formatDate(value: string): string {
  return new Date(value).toLocaleString();
}

function RevisionBody({ revision }: { revision: Revision }) {
  return (
    <dl className="revision">
      <dt>Title</dt>
      <dd>{revision.title}</dd>
      <dt>Abstract</dt>
      <dd>{revision.abstract || "Not provided"}</dd>
      <dt>Keywords</dt>
      <dd>
        {revision.keywords.length ? revision.keywords.join(", ") : "None"}
      </dd>
      <dt>Methodology summary</dt>
      <dd>{revision.methodology_summary || "Not provided"}</dd>
    </dl>
  );
}

export function ProposalListPage() {
  const proposals = useQuery({
    queryKey: proposalKeys.list(),
    queryFn: ({ signal }) => listProposals(signal),
    retry: false,
  });

  return (
    <section className="status-panel" aria-labelledby="proposals-heading">
      <div className="status-panel__heading">
        <div>
          <p className="eyebrow">Research</p>
          <h2 id="proposals-heading">My proposals</h2>
        </div>
        <Link className="button-link" to="/proposals/new">
          New proposal
        </Link>
      </div>
      {proposals.isPending ? <Loading label="Loading proposals…" /> : null}
      {proposals.isError ? (
        <>
          <ProblemNotice
            error={proposals.error}
            fallback="Proposals could not be loaded."
          />
          <button type="button" onClick={() => proposals.refetch()}>
            Retry
          </button>
        </>
      ) : null}
      {proposals.data?.items.length === 0 ? (
        <p role="status">
          You have no proposals yet. Start one to save your first revision.
        </p>
      ) : null}
      {proposals.data && proposals.data.items.length > 0 ? (
        <ul className="dependency-grid" aria-label="Proposals">
          {proposals.data.items.map((proposal) => (
            <li className="dependency-card" key={proposal.id}>
              <div>
                <h3>
                  <Link to={`/proposals/${proposal.id}`}>{proposal.title}</Link>
                </h3>
                <p>
                  {RESEARCH_TYPE_LABELS[proposal.research_type]} ·{" "}
                  {proposal.department.name} · revision{" "}
                  {proposal.current_version_number} · updated{" "}
                  {formatDate(proposal.updated_at)}
                </p>
              </div>
              <span className="status-badge status-badge--ready">
                {proposal.status}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

export function NewProposalPage({ me }: { me: Me }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const mutation = useMutation({
    mutationFn: (values: Parameters<typeof createProposal>[1]) =>
      createProposal(me.csrf_token, values),
    onSuccess: (proposal) => {
      queryClient.setQueryData(proposalKeys.detail(proposal.id), proposal);
      void queryClient.invalidateQueries({ queryKey: proposalKeys.list() });
      navigate(`/proposals/${proposal.id}`);
    },
  });

  return (
    <section className="status-panel" aria-labelledby="new-proposal-heading">
      <p className="eyebrow">Research</p>
      <h2 id="new-proposal-heading">New proposal</h2>
      <ProposalForm
        initial={{
          research_type: "BSC_PROJECT",
          title: "",
          abstract: "",
          keywords: [],
          methodology_summary: "",
        }}
        allowTypeChange
        submitLabel="Create draft"
        pending={mutation.isPending}
        error={mutation.error}
        onSubmit={(values) => mutation.mutate(values)}
      />
    </section>
  );
}

function useProposal(id: string) {
  return useQuery({
    queryKey: proposalKeys.detail(id),
    queryFn: ({ signal }) => getProposal(id, signal),
    retry: false,
  });
}

function ProposalUnavailable({ error }: { error: unknown }) {
  return isNotFound(error) ? (
    <div className="notice notice--warning" role="alert">
      <strong>Proposal not found.</strong>
      <span>It may not exist, or it is not available to your active role.</span>
    </div>
  ) : (
    <ProblemNotice error={error} fallback="The proposal could not be loaded." />
  );
}

export function ProposalDetailPage() {
  const { proposalId = "" } = useParams();
  const proposal = useProposal(proposalId);

  if (proposal.isPending) return <Loading label="Loading proposal…" />;
  if (!proposal.data) return <ProposalUnavailable error={proposal.error} />;
  const data = proposal.data;

  return (
    <section className="status-panel" aria-labelledby="proposal-heading">
      <div className="status-panel__heading">
        <div>
          <p className="eyebrow">
            {RESEARCH_TYPE_LABELS[data.research_type]} · {data.department.name}
          </p>
          <h2 id="proposal-heading">{data.title}</h2>
          <p>
            Status: {data.status} · current revision{" "}
            {data.current_version_number}
          </p>
        </div>
        <Link className="button-link" to={`/proposals/${data.id}/edit`}>
          Edit draft
        </Link>
      </div>
      <RevisionBody revision={data.current_revision} />
      <h3 id="history-heading">Revision history</h3>
      <ol aria-labelledby="history-heading" className="revision-history">
        {data.revisions.map((revision) => (
          <li key={revision.id}>
            <Link to={`/proposals/${data.id}/revisions/${revision.id}`}>
              Revision {revision.version_number}
            </Link>{" "}
            · {revision.title} · {formatDate(revision.created_at)}
            {revision.version_number === data.current_version_number
              ? " (current)"
              : ""}
          </li>
        ))}
      </ol>
    </section>
  );
}

export function EditProposalPage({ me }: { me: Me }) {
  const { proposalId = "" } = useParams();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const proposal = useProposal(proposalId);
  const mutation = useMutation({
    mutationFn: (values: Parameters<typeof saveRevision>[2]) =>
      saveRevision(me.csrf_token, proposalId, values),
    onSuccess: (updated) => {
      queryClient.setQueryData(proposalKeys.detail(updated.id), updated);
      void queryClient.invalidateQueries({ queryKey: proposalKeys.list() });
      navigate(`/proposals/${updated.id}`);
    },
  });

  if (proposal.isPending) return <Loading label="Loading proposal…" />;
  if (!proposal.data) return <ProposalUnavailable error={proposal.error} />;
  const data = proposal.data;
  const stale =
    isApiProblemError(mutation.error) &&
    mutation.error.code === "stale_revision";

  return (
    <section className="status-panel" aria-labelledby="edit-heading">
      <p className="eyebrow">Editing revision {data.current_version_number}</p>
      <h2 id="edit-heading">{data.title}</h2>
      <p className="hint">
        Saving creates revision {data.current_version_number + 1}. Earlier
        revisions never change.
      </p>
      {stale ? (
        <button
          type="button"
          onClick={() => {
            mutation.reset();
            void proposal.refetch();
          }}
        >
          Load the latest revision
        </button>
      ) : null}
      <ProposalForm
        key={data.current_version_number}
        initial={{
          research_type: data.research_type,
          ...data.current_revision,
        }}
        allowTypeChange={false}
        submitLabel="Save revision"
        pending={mutation.isPending}
        error={mutation.error}
        onSubmit={({ title, abstract, keywords, methodology_summary }) =>
          mutation.mutate({
            base_version_number: data.current_version_number,
            title,
            abstract,
            keywords,
            methodology_summary,
          })
        }
      />
    </section>
  );
}

export function RevisionPage() {
  const { proposalId = "", revisionId = "" } = useParams();
  const revision = useQuery({
    queryKey: proposalKeys.revision(revisionId),
    queryFn: ({ signal }) => getRevision(revisionId, signal),
    retry: false,
  });

  if (revision.isPending) return <Loading label="Loading revision…" />;
  if (!revision.data) return <ProposalUnavailable error={revision.error} />;

  return (
    <section className="status-panel" aria-labelledby="revision-heading">
      <p className="eyebrow">
        Saved {formatDate(revision.data.created_at)} · read-only
      </p>
      <h2 id="revision-heading">Revision {revision.data.version_number}</h2>
      <RevisionBody revision={revision.data} />
      <Link to={`/proposals/${proposalId}`}>Back to the current revision</Link>
    </section>
  );
}
