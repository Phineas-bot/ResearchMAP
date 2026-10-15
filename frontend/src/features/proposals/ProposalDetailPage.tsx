import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { Button } from "../../ui/Button";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { RevisionTrail } from "../../ui/RevisionTrail";
import { Notice } from "../../ui/States";
import { Tabs } from "../../ui/Tabs";
import { ExactTime, Rev } from "../../ui/When";
import { CheckPanel } from "../evidence/RelatedWorkPanel";
import {
  RelatedWorkAbout,
  RelatedWorkEvidence,
} from "../evidence/RelatedWorkReport";
import type { Me } from "../identity/api";
import {
  LiteratureAbout,
  PublishedLiteraturePanel,
} from "../literature/PublishedLiterature";
import {
  FullHistory,
  PageLoading,
  ProposalMeta,
  ProposalUnavailable,
  RevisionContent,
} from "./ProposalParts";
import { DecisionOutcome } from "./DecisionOutcome";
import { trailOf, useProposal, useRevision } from "./queries";
import { visibilityOf } from "./visibility";

type View = "current" | "history" | "evidence";

export function ProposalDetailPage({ me }: { me: Me }) {
  const { proposalId = "" } = useParams();
  const proposal = useProposal(proposalId);
  const [view, setView] = useState<View>("current");

  if (proposal.isPending) return <PageLoading label="Loading proposal…" />;
  if (!proposal.data) return <ProposalUnavailable error={proposal.error} />;
  const data = proposal.data;
  const reference = {
    id: data.current_revision.id,
    number: data.current_version_number,
  };
  const editable =
    data.status === "draft" || data.status === "revision_requested";

  return (
    <div className="page">
      <PageHeader
        breadcrumb={[
          { label: "Proposals", to: "/proposals" },
          { label: data.title },
        ]}
        title={data.title}
        meta={<ProposalMeta proposal={data} />}
        actions={
          editable ? (
            <>
              <Button asChild variant="secondary">
                <Link to={`/proposals/${data.id}/submit`}>
                  {data.status === "draft"
                    ? "Submit for review"
                    : "Resubmit for review"}
                </Link>
              </Button>
              <Button asChild variant="primary">
                <Link to={`/proposals/${data.id}/edit`}>Edit draft</Link>
              </Button>
            </>
          ) : null
        }
      />
      {data.status === "submitted" && data.submitted_at ? (
        <Notice tone="info" title="Submitted for review.">
          <Rev
            n={data.submitted_version_number ?? data.current_version_number}
          />{" "}
          was submitted on <ExactTime value={data.submitted_at} />. Your
          department coordinator reviews it next. Submitted revisions can't be
          edited or withdrawn.
        </Notice>
      ) : null}
      <DecisionOutcome proposal={data} />
      <div className="split">
        <div className="split__main">
          <Tabs
            label="Proposal"
            value={view}
            onValueChange={setView}
            items={[
              {
                value: "current",
                label: "Current revision",
                content: <RevisionContent revision={data.current_revision} />,
              },
              {
                value: "history",
                label: "Full history",
                content: <FullHistory proposal={data} />,
              },
              {
                value: "evidence",
                label: (
                  <>
                    Evidence <span className="advisory-tag">Advisory</span>
                  </>
                ),
                content: (
                  <div className="evidence-stack">
                    <RelatedWorkEvidence
                      me={me}
                      proposalId={data.id}
                      reference={reference}
                      audience="owner"
                      researchType={data.research_type}
                    />
                    <PublishedLiteraturePanel
                      me={me}
                      proposalId={data.id}
                      reference={reference}
                    />
                  </div>
                ),
              },
            ]}
          />
        </div>
        <div className="split__aside">
          {view === "evidence" ? (
            <>
              <RelatedWorkAbout me={me} proposalId={data.id} audience="owner" />
              <LiteratureAbout proposalId={data.id} />
            </>
          ) : (
            <>
              <RevisionTrail
                revisions={trailOf(data)}
                currentNumber={data.current_version_number}
                visibility={visibilityOf(data.status).sentence}
                onShowAll={() => setView("history")}
              />
              <CheckPanel
                me={me}
                proposalId={data.id}
                reference={reference}
                audience="owner"
                onViewReport={() => setView("evidence")}
              />
            </>
          )}
        </div>
      </div>
    </div>
  );
}

/** One saved revision, exactly as it was saved. */
export function RevisionPage() {
  const { proposalId = "", revisionId = "" } = useParams();
  const proposal = useProposal(proposalId);
  const revision = useRevision(revisionId);

  if (revision.isPending) return <PageLoading label="Loading revision…" />;
  if (!revision.data) return <ProposalUnavailable error={revision.error} />;
  const saved = revision.data;
  const visibility = proposal.data ? visibilityOf(proposal.data.status) : null;

  return (
    <div className="page">
      <PageHeader
        breadcrumb={[
          { label: "Proposals", to: "/proposals" },
          {
            label: proposal.data?.title ?? "Proposal",
            to: `/proposals/${proposalId}`,
          },
          { label: `Revision ${saved.version_number}` },
        ]}
        title={`Revision ${saved.version_number}`}
        meta={
          <>
            <span className="meta-item">
              <Icon name="history" size={14} />
              <span>
                Saved <ExactTime value={saved.created_at} /> · read-only
              </span>
            </span>
            {visibility ? (
              <span className="meta-item">
                <Icon name={visibility.icon} size={14} />
                <span>{visibility.sentence}</span>
              </span>
            ) : null}
          </>
        }
        actions={
          <Button asChild variant="secondary">
            <Link to={`/proposals/${proposalId}`}>
              Back to the current revision
            </Link>
          </Button>
        }
      />
      <Notice tone="info" title="Saved revisions never change.">
        This page shows <Rev n={saved.version_number} /> exactly as it was
        saved.
      </Notice>
      <div className="panel revision-sheet">
        <RevisionContent revision={saved} showTitle />
      </div>
    </div>
  );
}
