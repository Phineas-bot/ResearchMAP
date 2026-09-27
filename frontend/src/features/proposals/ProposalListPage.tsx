import { Fragment, useId, useState } from "react";
import { Link } from "react-router-dom";

import { StatusBadge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { Disclosure } from "../../ui/Disclosure";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { EmptyState, ProblemNotice, Skeleton } from "../../ui/States";
import { Rev, When } from "../../ui/When";
import { type ProposalSummary, RESEARCH_TYPE_LABELS } from "./api";
import { useProposals } from "./queries";
import { VISIBILITY_POLICY, visibilityOf } from "./visibility";

type Filter =
  | "all"
  | "draft"
  | "submitted"
  | "under_review"
  | "revision_requested"
  | "decided";

const FILTERS: readonly {
  value: Filter;
  label: string;
  matches: (status: string) => boolean;
}[] = [
  { value: "all", label: "All", matches: () => true },
  { value: "draft", label: "Draft", matches: (status) => status === "draft" },
  {
    value: "submitted",
    label: "Submitted",
    matches: (status) => status === "submitted",
  },
  {
    value: "under_review",
    label: "In review",
    matches: (status) => status === "under_review",
  },
  {
    value: "revision_requested",
    label: "Revision requested",
    matches: (status) => status === "revision_requested",
  },
  {
    value: "decided",
    label: "Decided",
    matches: (status) => status === "approved" || status === "rejected",
  },
];

function VisibilityPolicy() {
  return (
    <Disclosure summary="Who can see a proposal" className="panel policy">
      <p className="muted">
        Drafts never appear in anyone else&apos;s searches, counts or
        notifications.
      </p>
      <dl className="policy__list">
        {VISIBILITY_POLICY.map((rule) => (
          <Fragment key={rule.status}>
            <dt>{rule.status}</dt>
            <dd>{rule.who}</dd>
          </Fragment>
        ))}
      </dl>
    </Disclosure>
  );
}

function ProposalRow({ proposal }: { proposal: ProposalSummary }) {
  const visibility = visibilityOf(proposal.status);
  const status = proposal.status.toLowerCase();
  return (
    <li className="rows__row proposal-row">
      <div className="proposal-row__title">
        <Link to={`/proposals/${proposal.id}`} className="proposal-row__link">
          {proposal.title}
        </Link>
        <span className="proposal-row__type">
          {RESEARCH_TYPE_LABELS[proposal.research_type]} ·{" "}
          {proposal.department.name} ·{" "}
          <Rev n={proposal.current_version_number} />
        </span>
      </div>
      <div className="proposal-row__status">
        <StatusBadge status={proposal.status} />
      </div>
      <div className="proposal-row__change">
        <span>
          {status === "draft" ? (
            <>
              You saved <Rev n={proposal.current_version_number} />
            </>
          ) : status === "submitted" ? (
            <>
              You submitted{" "}
              <Rev
                n={
                  proposal.submitted_version_number ??
                  proposal.current_version_number
                }
              />
            </>
          ) : (
            "Updated"
          )}
        </span>
        <span className="muted">
          <When value={proposal.submitted_at ?? proposal.updated_at} />
        </span>
      </div>
      <div className="proposal-row__vis">
        <Icon name={visibility.icon} size={14} />
        <span>
          <span className="visually-hidden">Who can see it: </span>
          {visibility.short}
        </span>
      </div>
    </li>
  );
}

export function ProposalListPage() {
  const searchId = useId();
  const proposals = useProposals();
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");

  const items = proposals.data?.items ?? [];
  const empty = proposals.isSuccess && items.length === 0;
  const count = proposals.data?.total ?? 0;
  const needle = search.trim().toLowerCase();
  const matchesFilter =
    FILTERS.find((option) => option.value === filter) ?? FILTERS[0];
  const visible = items.filter(
    (proposal) =>
      matchesFilter.matches(proposal.status.toLowerCase()) &&
      (!needle || proposal.title.toLowerCase().includes(needle)),
  );

  return (
    <div className="page">
      <PageHeader
        title="Proposals"
        description={
          proposals.isPending
            ? "Loading your proposals…"
            : proposals.isError
              ? "Proposals you own"
              : `${count} ${count === 1 ? "proposal" : "proposals"} you own`
        }
        actions={
          empty ? null : (
            <Button asChild variant="primary">
              <Link to="/proposals/new">
                <Icon name="plus" />
                New proposal
              </Link>
            </Button>
          )
        }
      />

      {proposals.isPending ? (
        <Skeleton label="Loading proposals…" rows={3} />
      ) : null}

      {proposals.isError ? (
        <ProblemNotice
          variant="page"
          error={proposals.error}
          title="Your proposals couldn't be loaded"
          fallback="Nothing was changed. Try again in a moment."
          onRetry={() => void proposals.refetch()}
        />
      ) : null}

      {empty ? (
        <EmptyState
          title="You have no proposals yet"
          actions={
            <Button asChild variant="primary" size="lg">
              <Link to="/proposals/new">
                <Icon name="plus" />
                Start a proposal
              </Link>
            </Button>
          }
        >
          <p>
            A proposal describes the research you plan to do: its question,
            method and the work it builds on. It stays private to you while you
            draft it. Your department coordinator reads it only after you submit
            it.
          </p>
          <p>Every save keeps a revision you can go back to.</p>
        </EmptyState>
      ) : null}

      {items.length > 0 ? (
        <>
          <div className="list-toolbar">
            <SegmentedControl
              label="Filter by status"
              value={filter}
              onValueChange={setFilter}
              options={FILTERS.map((option) => ({
                value: option.value,
                label: option.label,
                count: items.filter((proposal) =>
                  option.matches(proposal.status.toLowerCase()),
                ).length,
              }))}
            />
            <div className="search-input">
              <label htmlFor={searchId} className="visually-hidden">
                Filter by title
              </label>
              <Icon name="search" size={15} />
              <input
                id={searchId}
                className="input"
                type="search"
                placeholder="Filter by title"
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
                <Button
                  onClick={() => {
                    setFilter("all");
                    setSearch("");
                  }}
                >
                  Show all proposals
                </Button>
              }
            >
              <p>Try another status or a different part of the title.</p>
            </EmptyState>
          ) : (
            <div className="rows rows--proposals">
              <div className="rows__head" aria-hidden="true">
                <span>Proposal</span>
                <span>Status</span>
                <span>Last change</span>
                <span>Who can see it</span>
              </div>
              <ul className="rows__list" aria-label="Proposals">
                {visible.map((proposal) => (
                  <ProposalRow key={proposal.id} proposal={proposal} />
                ))}
              </ul>
            </div>
          )}
        </>
      ) : null}

      {proposals.isPending ? null : <VisibilityPolicy />}
    </div>
  );
}
