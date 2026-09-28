import { useId } from "react";
import { Link } from "react-router-dom";

import { Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { ExactTime, Rev, When } from "../../ui/When";
import type { ProposalDecision, ProposalDetail } from "./api";
import { useDecisions } from "./queries";
import { roleLabel } from "./roles";

function decider(decision: ProposalDecision): string {
  return `${decision.decided_by.display_name}, ${roleLabel(decision.decided_by_role)}`;
}

/** Statuses a decision explains to the researcher. */
const DECIDED = new Set(["revision_requested", "approved", "rejected"]);

/**
 * What the coordinator decided and what the researcher does next (RM-023). A revision
 * request follows the approved editor design: who asked, when, and their words.
 */
export function DecisionOutcome({ proposal }: { proposal: ProposalDetail }) {
  const titleId = useId();
  const relevant = DECIDED.has(proposal.status);
  const decisions = useDecisions(proposal.id, relevant);
  if (!relevant) return null;
  if (decisions.isPending) {
    return <Skeleton label="Loading the decision…" rows={1} />;
  }
  if (decisions.isError) {
    return (
      <ProblemNotice
        error={decisions.error}
        fallback="The decision couldn't be loaded. Nothing was changed."
        onRetry={() => void decisions.refetch()}
      />
    );
  }
  const latest = decisions.data[0];
  if (!latest) return null;

  if (proposal.status === "revision_requested") {
    return (
      <section className="feedback" aria-labelledby={titleId}>
        <p id={titleId} className="feedback__meta">
          <span className="feedback__dot" aria-hidden="true" />
          <span>
            Changes requested on <Rev n={latest.version_number} /> ·{" "}
            {decider(latest)} · <When value={latest.decided_at} />
          </span>
        </p>
        <blockquote className="feedback__quote">{latest.rationale}</blockquote>
        <p className="feedback__next">
          Next: edit the proposal to address this, then resubmit it. Your
          coordinator keeps seeing <Rev n={latest.version_number} /> until you
          do.
        </p>
      </section>
    );
  }

  if (proposal.status === "approved") {
    return (
      <Notice tone="success" title="Approved.">
        <p>
          {decider(latest)} approved <Rev n={latest.version_number} /> on{" "}
          <ExactTime value={latest.decided_at} />.
          {proposal.research_work ? (
            <>
              {" "}
              It is now an active research work, “
              <Link to={`/research-works/${proposal.research_work.id}`}>
                {proposal.research_work.title}
              </Link>
              ”.
            </>
          ) : null}
        </p>
        {latest.rationale ? (
          <blockquote className="feedback__quote">
            {latest.rationale}
          </blockquote>
        ) : null}
        {proposal.research_work ? (
          <p>
            Next: follow its workflow on the{" "}
            <Link to={`/research-works/${proposal.research_work.id}`}>
              research work page
            </Link>
            .
          </p>
        ) : null}
      </Notice>
    );
  }

  return (
    <Notice tone="warning" title="Rejected.">
      <p>
        {decider(latest)} rejected <Rev n={latest.version_number} /> on{" "}
        <ExactTime value={latest.decided_at} />.
      </p>
      <blockquote className="feedback__quote">{latest.rationale}</blockquote>
      <p>
        This proposal is closed.{" "}
        <Link to="/proposals/new">Start a new proposal</Link> if you want to try
        a different approach.
      </p>
    </Notice>
  );
}
