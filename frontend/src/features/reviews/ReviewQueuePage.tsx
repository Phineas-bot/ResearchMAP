import { useId, useState } from "react";
import { Link } from "react-router-dom";

import { StatusBadge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { EmptyState, ProblemNotice, Skeleton } from "../../ui/States";
import { formatWaiting } from "../../ui/time";
import { ExactTime, Rev } from "../../ui/When";
import type { CheckSummary } from "../evidence/api";
import { useLatestChecks } from "../evidence/queries";
import { RelatedWorkPill } from "../evidence/RelatedWorkPanel";
import type { Me } from "../identity/api";
import { type ProposalStatus, type ProposalSummary } from "../proposals/api";
import { useProposals } from "../proposals/queries";
import { isFiltered, NO_FILTER, useResearchFilter } from "../semesters/filters";
import {
  ResearchChips,
  ResearchFilterBar,
} from "../semesters/ResearchFilterBar";

/** undefined while loading, null when no check has run, or the latest check. */
type RowCheck = CheckSummary | null | undefined | "unavailable";
type Tab = "to_review" | "awaiting" | "decided";

const AWAITING: readonly ProposalStatus[] = ["revision_requested"];
const DECIDED: readonly ProposalStatus[] = ["approved", "rejected"];

const EMPTY: Record<
  Tab,
  { title: string; text: (department: string) => string }
> = {
  to_review: {
    title: "No proposals are waiting for review",
    text: (department) =>
      `Proposals appear here after a researcher in ${department} submits one. Drafts are never shown or counted.`,
  },
  awaiting: {
    title: "No proposals are waiting for resubmission",
    text: () =>
      "Proposals you return for revision appear here until the researcher resubmits them.",
  },
  decided: {
    title: "No proposals have been decided yet",
    text: () => "Approved and rejected proposals appear here.",
  },
};

function Submitted({ proposal }: { proposal: ProposalSummary }) {
  return (
    <div className="queue-row__submitted">
      <span>
        <span className="visually-hidden">Submitted </span>
        <Rev
          n={
            proposal.submitted_version_number ?? proposal.current_version_number
          }
        />
      </span>
      <span className="muted">
        <ExactTime value={proposal.submitted_at ?? proposal.updated_at} />
      </span>
    </div>
  );
}

function Title({ proposal }: { proposal: ProposalSummary }) {
  return (
    <div className="queue-row__title">
      <Link to={`/review-queue/${proposal.id}`} className="queue-row__link">
        {proposal.title}
      </Link>
      <span className="queue-row__meta">
        <span>{proposal.owner.display_name}</span>
        <ResearchChips
          researchType={proposal.research_type}
          semester={proposal.semester}
        />
      </span>
    </div>
  );
}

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
      <Title proposal={proposal} />
      <Submitted proposal={proposal} />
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

function OutcomeRow({ proposal }: { proposal: ProposalSummary }) {
  return (
    <li className="rows__row queue-row queue-row--outcome">
      <Title proposal={proposal} />
      <Submitted proposal={proposal} />
      <div className="queue-row__outcome">
        <span className="visually-hidden">Status: </span>
        <StatusBadge status={proposal.status} />
        <span className="muted">
          {proposal.decided_at ? (
            <ExactTime value={proposal.decided_at} />
          ) : (
            "Waiting for the researcher"
          )}
        </span>
      </div>
    </li>
  );
}

/**
 * The Department Coordinator's queue: submitted proposals oldest first, those
 * returned for revision, and those decided. Drafts are filtered out by the API query.
 */
export function ReviewQueuePage({ me }: { me: Me }) {
  const searchId = useId();
  const [tab, setTab] = useState<Tab>("to_review");
  const [filter, setFilter] = useResearchFilter();
  const toReview = useProposals([], filter);
  const awaiting = useProposals(AWAITING, filter);
  const decided = useProposals(DECIDED, filter);
  const [search, setSearch] = useState("");
  const department =
    me.active_role?.scope.department?.name ?? "Your department";
  const proposals =
    tab === "to_review" ? toReview : tab === "awaiting" ? awaiting : decided;

  const items = proposals.data?.items ?? [];
  const total = proposals.data?.total ?? 0;
  const checks = useLatestChecks(
    tab === "to_review" ? items.map((proposal) => proposal.id) : [],
  );
  const checkOf = (id: string): RowCheck =>
    checks.isError ? "unavailable" : checks.data?.[id];
  const needle = search.trim().toLowerCase();
  const visible = items.filter(
    (proposal) =>
      !needle ||
      proposal.title.toLowerCase().includes(needle) ||
      proposal.owner.display_name.toLowerCase().includes(needle),
  );
  const empty = EMPTY[tab];

  return (
    <div className="page">
      <PageHeader
        title="Proposal review queue"
        description={`${department} · proposals appear here only after a researcher submits them`}
      />

      <SegmentedControl
        label="Queue"
        value={tab}
        onValueChange={(next) => {
          setTab(next);
          setSearch("");
        }}
        options={[
          {
            value: "to_review",
            label: "To review",
            count: toReview.data?.total,
          },
          {
            value: "awaiting",
            label: "Awaiting resubmission",
            count: awaiting.data?.total,
          },
          { value: "decided", label: "Decided", count: decided.data?.total },
        ]}
      />

      <ResearchFilterBar filter={filter} onChange={setFilter} />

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

      {proposals.isSuccess && items.length === 0 && isFiltered(filter) ? (
        <EmptyState
          icon="search"
          title="No proposals match these filters"
          actions={
            <Button onClick={() => setFilter(NO_FILTER)}>
              Show every research type and semester
            </Button>
          }
        >
          <p>Choose another research type or semester.</p>
        </EmptyState>
      ) : null}

      {proposals.isSuccess && items.length === 0 && !isFiltered(filter) ? (
        <EmptyState icon="doc" title={empty.title}>
          <p>{empty.text(department)}</p>
        </EmptyState>
      ) : null}

      {items.length > 0 ? (
        <>
          <div className="list-toolbar">
            <p className="num">
              {total === 1 ? "1 proposal" : `${total} proposals`}
              {tab === "to_review" ? " to review" : ""}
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
          ) : tab === "to_review" ? (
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
          ) : (
            <div className="rows rows--outcomes">
              <div className="rows__head" aria-hidden="true">
                <span>Proposal</span>
                <span>Submitted</span>
                <span>Status</span>
              </div>
              <ul
                className="rows__list"
                aria-label={
                  tab === "awaiting"
                    ? "Proposals awaiting resubmission"
                    : "Decided proposals"
                }
              >
                {visible.map((proposal) => (
                  <OutcomeRow key={proposal.id} proposal={proposal} />
                ))}
              </ul>
            </div>
          )}
          {total > items.length ? (
            <p className="muted">
              Showing {items.length} of {total} proposals.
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
