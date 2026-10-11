import { useQuery } from "@tanstack/react-query";
import { useId } from "react";
import { Link } from "react-router-dom";

import type { Me } from "../features/identity/api";
import { describeScope, navigationFor } from "../features/identity/navigation";
import {
  listProposals,
  type ProposalSummary,
  proposalKeys,
  RESEARCH_TYPE_LABELS,
} from "../features/proposals/api";
import { visibilityOf } from "../features/proposals/visibility";
import { ResearchTypeSummary } from "../features/research_works/ResearchTypeSummary";
import { ResearchWorksPanel } from "../features/research_works/ResearchWorksPanel";
import { StatusBadge } from "../ui/Badge";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { PageHeader } from "../ui/PageHeader";
import { EmptyState, ProblemNotice, Skeleton } from "../ui/States";
import { greeting } from "../ui/time";
import { Rev, When } from "../ui/When";

function newestFirst(items: readonly ProposalSummary[]): ProposalSummary[] {
  return [...items].sort((a, b) => b.updated_at.localeCompare(a.updated_at));
}

/** The researcher's proposals: the one to continue first, then the rest. */
function ProposalOverview() {
  const nextStepId = useId();
  const othersId = useId();
  const proposals = useQuery({
    queryKey: proposalKeys.list(),
    queryFn: ({ signal }) => listProposals(signal),
    retry: false,
  });

  if (proposals.isPending) {
    return <Skeleton label="Loading your proposals…" rows={2} />;
  }
  if (proposals.isError) {
    return (
      <ProblemNotice
        error={proposals.error}
        title="Your proposals couldn't be loaded"
        fallback="Check your connection, then try again."
        onRetry={() => void proposals.refetch()}
      />
    );
  }

  const [latest, ...others] = newestFirst(proposals.data.items);
  if (!latest) {
    return (
      <EmptyState
        title="You have no proposals yet"
        actions={
          <Button asChild variant="primary">
            <Link to="/proposals/new">
              <Icon name="plus" />
              Start a proposal
            </Link>
          </Button>
        }
      >
        <p>
          A proposal describes the research you plan to do. It stays private to
          you while you draft it, and every save keeps a revision you can go
          back to.
        </p>
      </EmptyState>
    );
  }

  const visibility = visibilityOf(latest.status);
  return (
    <>
      <section className="section" aria-labelledby={nextStepId}>
        <h2 id={nextStepId} className="section__title">
          Your next step
        </h2>
        <article className="panel next-step">
          <div className="next-step__head">
            <div>
              <h3 className="next-step__title">{latest.title}</h3>
              <p className="next-step__text">
                {RESEARCH_TYPE_LABELS[latest.research_type]} ·{" "}
                <Rev n={latest.current_version_number} />{" "}
                {latest.submitted_at ? "submitted" : "saved"}{" "}
                <When value={latest.submitted_at ?? latest.updated_at} />.{" "}
                {visibility.sentence}.
              </p>
            </div>
            <StatusBadge status={latest.status} />
          </div>
          <div className="next-step__actions">
            {latest.status === "draft" ? (
              <Button asChild variant="primary">
                <Link to={`/proposals/${latest.id}/edit`}>
                  Continue editing
                </Link>
              </Button>
            ) : null}
            <Link className="link-quiet" to={`/proposals/${latest.id}`}>
              View the proposal and history
            </Link>
          </div>
        </article>
      </section>

      <section className="section" aria-labelledby={othersId}>
        <div className="section__head">
          <h2 id={othersId} className="section__title">
            Your other proposals
          </h2>
          <Link className="link-quiet" to="/proposals">
            All proposals
          </Link>
        </div>
        {others.length === 0 ? (
          <p className="muted">
            This is your only proposal. New ones appear here.
          </p>
        ) : (
          <ul className="panel compact-list">
            {others.slice(0, 4).map((proposal) => (
              <li className="compact-list__item" key={proposal.id}>
                <div className="compact-list__title">
                  <Link to={`/proposals/${proposal.id}`}>{proposal.title}</Link>
                  <span className="compact-list__meta">
                    {RESEARCH_TYPE_LABELS[proposal.research_type]} ·{" "}
                    {visibilityOf(proposal.status).sentence}
                  </span>
                </div>
                <StatusBadge status={proposal.status} />
                <span className="compact-list__meta">
                  {proposal.submitted_at ? "Submitted" : "Saved"}{" "}
                  <When value={proposal.submitted_at ?? proposal.updated_at} />
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

/** Roles without the research workspace get links to their own areas. */
function WorkspaceAreas({ me }: { me: Me }) {
  const titleId = useId();
  const areas = navigationFor(me.capabilities).filter(
    (item) => item.to !== "/workspace",
  );

  if (areas.length === 0) {
    return (
      <EmptyState
        icon="info"
        title="Your active role has no workspace areas yet"
      >
        <p>
          {me.roles.length > 1
            ? "Switch to another role you hold to open its workspace."
            : "Your ResearchMAP administrator can grant you a role."}
        </p>
      </EmptyState>
    );
  }
  return (
    <section className="section" aria-labelledby={titleId}>
      <h2 id={titleId} className="section__title">
        Your workspace
      </h2>
      <ul className="panel area-list">
        {areas.map((area) => (
          <li key={area.to}>
            <Link to={area.to}>
              {area.label}
              <Icon name="chevronRight" />
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function DashboardPage({ me }: { me: Me }) {
  const role = me.active_role
    ? `${me.active_role.role_name} · ${describeScope(me.active_role)}`
    : "No active role assigned";

  return (
    <div className="page">
      <PageHeader
        title={`${greeting()}, ${me.user.display_name}`}
        description={role}
      />
      <div className="split">
        <div className="split__main">
          {me.capabilities.includes("workspace.research") ? (
            <ProposalOverview />
          ) : (
            <>
              <ResearchTypeSummary />
              <WorkspaceAreas me={me} />
            </>
          )}
        </div>
        <div className="split__aside">
          <ResearchWorksPanel />
        </div>
      </div>
    </div>
  );
}
