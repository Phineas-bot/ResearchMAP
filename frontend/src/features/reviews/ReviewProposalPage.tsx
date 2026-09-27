import { useParams } from "react-router-dom";

import { StatusBadge } from "../../ui/Badge";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { Notice } from "../../ui/States";
import { ExactTime, Rev } from "../../ui/When";
import { RESEARCH_TYPE_LABELS } from "../proposals/api";
import {
  PageLoading,
  ProposalUnavailable,
  RevisionContent,
} from "../proposals/ProposalParts";
import { useProposal } from "../proposals/queries";

const QUEUE = { label: "Review queue", to: "/review-queue" };

/** A submitted proposal as its Department Coordinator sees it: the submitted revision only. */
export function ReviewProposalPage() {
  const { proposalId = "" } = useParams();
  const proposal = useProposal(proposalId);

  if (proposal.isPending) return <PageLoading label="Loading proposal…" />;
  if (!proposal.data) {
    return <ProposalUnavailable error={proposal.error} back={QUEUE} />;
  }
  const data = proposal.data;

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
                <Rev n={data.current_version_number} /> submitted{" "}
                <ExactTime value={data.submitted_at ?? data.updated_at} />
              </span>
            </span>
          </>
        }
      />
      <Notice tone="info" title="Submitted revision, read-only.">
        The researcher and the {data.department.name} department coordinator can
        see it. Unsubmitted drafts are never shown here.
      </Notice>
      <div className="panel revision-sheet">
        <RevisionContent revision={data.current_revision} showTitle />
      </div>
    </div>
  );
}
