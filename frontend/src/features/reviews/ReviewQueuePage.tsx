import { useId, useState } from "react";
import { Link } from "react-router-dom";

import { Button } from "../../ui/Button";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { EmptyState, ProblemNotice, Skeleton } from "../../ui/States";
import { formatWaiting } from "../../ui/time";
import { ExactTime, Rev } from "../../ui/When";
import type { CheckSummary } from "../evidence/api";
import { useLatestChecks } from "../evidence/queries";
import { RelatedWorkPill } from "../evidence/RelatedWorkPanel";
import type { Me } from "../identity/api";
import { type ProposalSummary, RESEARCH_TYPE_LABELS } from "../proposals/api";
import { useProposals } from "../proposals/queries";

/** undefined while loading, null when no check has run, or the latest check. */
type RowCheck = CheckSummary | null | undefined | "unavailable";

function QueueRow({
  proposal,
  check,
}: {
  proposal: ProposalSummary;
  check: RowCheck;
}) {
  const submittedAt = proposal.submitted_at ?? proposal.updated_at;
  return (
    <li className="rows__row queue-row">
      <div className="queue-row__title">
        <Link to={`/review-queue/${proposal.id}`} className="queue-row__link">
          {proposal.title}
        </Link>
        <span className="queue-row__meta">
          {proposal.owner.display_name} ·{" "}
          {RESEARCH_TYPE_LABELS[proposal.research_type]}
        </span>
      </div>
      <div className="queue-row__submitted">
        <span>
          <span className="visually-hidden">Submitted </span>
          <Rev
            n={
              proposal.submitted_version_number ??
              proposal.current_version_number
            }
          />
        </span>
        <span className="muted">
          <ExactTime value={submittedAt} />
        </span>
      </div>
      <div className="queue-row__waiting">
        <span className="visually-hidden">Waiting: </span>
        {formatWaiting(submittedAt)}
      </div>
      <div className="queue-row__related">
        <span className="visually-hidden">Related work: </span>
        {check === undefined ? (
          <span className="muted">Loading…</span>
        ) : check === "unavailable" ? (
          <span className="muted">Unavailable</span>
        ) : (
          <RelatedWorkPill check={check} />
        )}
      </div>
    </li>
  );
}

/**
 * The Department Coordinator's queue: proposals submitted in their department,
 * oldest first. Drafts are filtered out by the API query itself.
 */
export function ReviewQueuePage({ me }: { me: Me }) {
  const searchId = useId();
  const proposals = useProposals();
  const [search, setSearch] = useState("");
  const department =
    me.active_role?.scope.department?.name ?? "Your department";

  const items = proposals.data?.items ?? [];
  const total = proposals.data?.total ?? 0;
  const checks = useLatestChecks(items.map((proposal) => proposal.id));
  const checkOf = (id: string): RowCheck =>
    checks.isError ? "unavailable" : checks.data?.[id];
  const needle = search.trim().toLowerCase();
  const visible = items.filter(
    (proposal) =>
      !needle ||
      proposal.title.toLowerCase().includes(needle) ||
      proposal.owner.display_name.toLowerCase().includes(needle),
  );

  return (
    <div className="page">
      <PageHeader
        title="Proposal review queue"
        description={`${department} · proposals appear here only after a researcher submits them`}
      />

      {proposals.isPending ? (
        <Skeleton label="Loading the review queue…" rows={3} />
      ) : null}

      {proposals.isError ? (
        <ProblemNotice
          variant="page"
          error={proposals.error}
          title="The review queue couldn't be loaded"
          fallback="Nothing was changed. Try again in a moment."
          onRetry={() => void proposals.refetch()}
        />
      ) : null}

      {proposals.isSuccess && items.length === 0 ? (
        <EmptyState icon="doc" title="No proposals are waiting for review">
          <p>
            Proposals appear here after a researcher in {department} submits
            one. Drafts are never shown or counted.
          </p>
        </EmptyState>
      ) : null}

      {items.length > 0 ? (
        <>
          <div className="list-toolbar">
            <p className="num">
              {total === 1 ? "1 proposal" : `${total} proposals`} to review
            </p>
            <div className="search-input">
              <label htmlFor={searchId} className="visually-hidden">
                Filter by title or researcher
              </label>
              <Icon name="search" size={15} />
              <input
                id={searchId}
                className="input"
                type="search"
                placeholder="Filter by title or researcher"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </div>
          </div>
          {visible.length === 0 ? (
            <EmptyState
              icon="search"
              title="No proposals match"
              actions={
                <Button onClick={() => setSearch("")}>
                  Show all proposals
                </Button>
              }
            >
              <p>Try part of a title or a researcher's name.</p>
            </EmptyState>
          ) : (
            <div className="rows rows--queue">
              <div className="rows__head" aria-hidden="true">
                <span>Proposal</span>
                <span>Submitted</span>
                <span>Waiting</span>
                <span>Related work</span>
              </div>
              <ul className="rows__list" aria-label="Submitted proposals">
                {visible.map((proposal) => (
                  <QueueRow
                    key={proposal.id}
                    proposal={proposal}
                    check={checkOf(proposal.id)}
                  />
                ))}
              </ul>
            </div>
          )}
          {total > items.length ? (
            <p className="muted">
              Showing the {items.length} oldest of {total} submitted proposals.
            </p>
          ) : null}
          <p className="meta-item muted">
            <Icon name="lock" size={14} />
            <span>
              Drafts and unsubmitted revisions never appear here, and are not
              counted.
            </span>
          </p>
        </>
      ) : null}
    </div>
  );
}
