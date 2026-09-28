import { useState } from "react";
import { useParams } from "react-router-dom";

import { StatusBadge } from "../../ui/Badge";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { Notice } from "../../ui/States";
import { Tabs } from "../../ui/Tabs";
import { ExactTime, Rev } from "../../ui/When";
import { CheckPanel } from "../evidence/RelatedWorkPanel";
import {
  RelatedWorkAbout,
  RelatedWorkEvidence,
} from "../evidence/RelatedWorkReport";
import type { Me } from "../identity/api";
import { RESEARCH_TYPE_LABELS } from "../proposals/api";
import {
  PageLoading,
  ProposalUnavailable,
  RevisionContent,
} from "../proposals/ProposalParts";
import { useProposal } from "../proposals/queries";
import { DecisionPanel } from "./DecisionPanel";

const QUEUE = { label: "Review queue", to: "/review-queue" };

type View = "revision" | "evidence";

/** A submitted proposal as its Department Coordinator sees it: the submitted revision only. */
export function ReviewProposalPage({ me }: { me: Me }) {
  const { proposalId = "" } = useParams();
  const proposal = useProposal(proposalId);
  const [view, setView] = useState<View>("revision");

  if (proposal.isPending) return <PageLoading label="Loading proposal…" />;
  if (!proposal.data) {
    return <ProposalUnavailable error={proposal.error} back={QUEUE} />;
  }
  const data = proposal.data;
  const submittedNumber =
    data.submitted_version_number ?? data.current_version_number;
  // For a coordinator the current revision is the submitted one.
  const reference = { id: data.current_revision.id, number: submittedNumber };

  return (
    <div className="page">
      <PageHeader
        breadcrumb={[QUEUE, { label: data.title }]}
        title={data.title}
        meta={
          <>
            <StatusBadge status={data.status} />
            <span>
              {data.owner.display_name} ·{" "}
              {RESEARCH_TYPE_LABELS[data.research_type]} ·{" "}
              {data.department.name}
            </span>
            <span className="meta-item">
              <Icon name="history" size={14} />
              <span>
                <Rev n={submittedNumber} /> submitted{" "}
                <ExactTime value={data.submitted_at ?? data.updated_at} />
              </span>
            </span>
          </>
        }
      />
      <div className="split">
        <div className="split__main">
          <Tabs
            label="Proposal"
            value={view}
            onValueChange={setView}
            items={[
              {
                value: "revision",
                label: "Submitted revision",
                content: (
                  <>
                    <Notice tone="info" title="Submitted revision, read-only.">
                      The researcher and the {data.department.name} department
                      coordinator can see it. Unsubmitted drafts are never shown
                      here, including new revisions after a revision request.
                    </Notice>
                    <div className="panel revision-sheet">
                      <RevisionContent
                        revision={data.current_revision}
                        showTitle
                      />
                    </div>
                  </>
                ),
              },
              {
                value: "evidence",
                label: (
                  <>
                    Evidence <span className="advisory-tag">Advisory</span>
                  </>
                ),
                content: (
                  <RelatedWorkEvidence
                    me={me}
                    proposalId={data.id}
                    reference={reference}
                    audience="department"
                    researchType={data.research_type}
                  />
                ),
              },
            ]}
          />
        </div>
        <div className="split__aside">
          {view === "evidence" ? (
            <RelatedWorkAbout
              me={me}
              proposalId={data.id}
              audience="department"
            />
          ) : (
            <>
              <DecisionPanel me={me} proposal={data} />
              <CheckPanel
                me={me}
                proposalId={data.id}
                reference={reference}
                audience="department"
                onViewReport={() => setView("evidence")}
              />
            </>
          )}
        </div>
      </div>
    </div>
  );
}
