import type { ReactNode } from "react";

import { AdvisoryPanel } from "../../ui/AdvisoryPanel";
import { Button } from "../../ui/Button";
import { Icon } from "../../ui/Icon";
import { ProblemNotice, Skeleton } from "../../ui/States";
import { ExactTime, Rev, When } from "../../ui/When";
import type { Me } from "../identity/api";
import type { LiteratureSearch, LiteratureWork } from "./api";
import { isSearching, useFindLiterature, useLiterature } from "./queries";

const TITLE = "Published literature";
const CLOSING =
  "From OpenAlex, an open index of scholarly works. These are not ResearchMAP records. They inform your literature review and never approve or reject a proposal.";

export interface LiteratureReference {
  /** The proposal's current revision, which a new search uses. */
  id: string;
  number: number;
}

function Sends() {
  return (
    <p className="literature__sends">
      <Icon name="send" size={14} />
      <span>
        Sends this revision's title and keywords to OpenAlex. Nothing else
        leaves ResearchMAP.
      </span>
    </p>
  );
}

function NewTab() {
  return <span className="visually-hidden">, opens in a new tab</span>;
}

/** Where the results came from, and exactly what was sent (policy 4.3). */
function Source({ search }: { search: LiteratureSearch }) {
  const keywords = search.query.keywords;
  return (
    <div className="literature__source">
      <span className="literature__external">
        <Icon name="external" size={12} />
        External · {search.provider.name}
      </span>
      <span className="literature__query">
        Searched for <q>{search.query.title}</q>
        {keywords.length > 0 ? (
          <>
            {" "}
            with keywords <q>{keywords.join(", ")}</q>
          </>
        ) : null}
      </span>
    </div>
  );
}

function authorsOf(work: LiteratureWork): string {
  const named = work.authors.join(", ");
  return work.author_count > work.authors.length ? `${named}, et al.` : named;
}

function citations(count: number): string {
  return `${count.toLocaleString("en")} ${count === 1 ? "citation" : "citations"}`;
}

function Works({ works }: { works: LiteratureWork[] }) {
  return (
    <ol
      className="literature__works"
      aria-label="Published works from OpenAlex"
    >
      {works.map((work) => (
        <li key={work.rank} className="literature__work">
          <span className="literature__rank" aria-hidden="true">
            {work.rank}
          </span>
          <div className="literature__main">
            <p className="literature__title">
              <a href={work.url} target="_blank" rel="noopener noreferrer">
                {work.title}
                <Icon name="external" size={11} />
                <NewTab />
              </a>
            </p>
            {work.authors.length > 0 ? (
              <p className="literature__authors">{authorsOf(work)}</p>
            ) : null}
            <p className="literature__meta">
              {work.year !== null ? <span>{work.year}</span> : null}
              {work.venue ? <span>{work.venue}</span> : null}
              <span className="literature__count">
                {citations(work.cited_by_count)}
              </span>
              {work.open_access_url ? (
                <a
                  className="literature__open"
                  href={work.open_access_url}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Open access
                  <NewTab />
                </a>
              ) : null}
            </p>
          </div>
        </li>
      ))}
    </ol>
  );
}

function failureText(search: LiteratureSearch): ReactNode {
  if (search.failure_kind === "rate_limited") {
    return "OpenAlex's daily limit for this site is used up. Try again tomorrow.";
  }
  const reason =
    search.failure_kind === "rejected"
      ? "OpenAlex didn't accept this search."
      : "OpenAlex couldn't be reached.";
  return (
    <>
      {reason} Nothing was changed.
      {search.failure_reference ? (
        <>
          {" "}
          Reference: <span className="mono">{search.failure_reference}</span>
        </>
      ) : null}
    </>
  );
}

/**
 * Published works on a proposal's title and keywords, from OpenAlex (RM-115).
 * Only the proposal's owner sees it; the search runs only when they ask.
 */
export function PublishedLiteraturePanel({
  me,
  proposalId,
  reference,
}: {
  me: Me;
  proposalId: string;
  reference: LiteratureReference;
}) {
  const literature = useLiterature(proposalId);
  const find = useFindLiterature(me, proposalId);

  if (literature.isPending) {
    return <Skeleton label="Loading published literature…" rows={2} />;
  }
  if (literature.isError) {
    return (
      <ProblemNotice
        error={literature.error}
        fallback="Published literature couldn't be loaded. Nothing was changed."
        onRetry={() => void literature.refetch()}
      />
    );
  }

  const { enabled, search } = literature.data;
  const shared = {
    title: TITLE,
    headingLevel: 2,
    disclaimer: CLOSING,
  } as const;
  const button = (label: ReactNode) => (
    <div className="literature__actions">
      <Button
        variant="advisory"
        size="sm"
        disabled={find.isPending}
        onClick={() => find.mutate(reference.id)}
      >
        {find.isPending ? "Starting…" : label}
      </Button>
    </div>
  );
  const findProblem = find.isError ? (
    <ProblemNotice
      error={find.error}
      fallback="The search couldn't be started. Try again in a moment."
    />
  ) : null;

  if (!enabled && (search === null || search.status !== "completed")) {
    return (
      <div className="literature" aria-live="polite">
        <AdvisoryPanel {...shared}>
          <p className="muted">
            Published literature search is turned off on this site.
          </p>
        </AdvisoryPanel>
      </div>
    );
  }

  if (search === null) {
    return (
      <div className="literature" aria-live="polite">
        <AdvisoryPanel {...shared} provenance="Not run yet">
          <p>Find papers already published on this topic, from OpenAlex.</p>
          <Sends />
          {button("Find published literature")}
        </AdvisoryPanel>
        {findProblem}
      </div>
    );
  }

  if (isSearching(search)) {
    return (
      <div className="literature" aria-live="polite">
        <AdvisoryPanel
          {...shared}
          provenance={
            <>
              Started <When value={search.requested_at} />
            </>
          }
        >
          <p className="advisory__working">
            <Icon name="refresh" size={15} />
            <span>Searching OpenAlex…</span>
          </p>
          <Source search={search} />
        </AdvisoryPanel>
      </div>
    );
  }

  const older = search.version_number < reference.number;
  const again = older ? (
    <>
      Search again with <Rev n={reference.number} />
    </>
  ) : null;

  if (search.status === "failed") {
    return (
      <div className="literature" aria-live="polite">
        <AdvisoryPanel
          {...shared}
          provenance={
            <>
              Tried <When value={search.completed_at ?? search.requested_at} />
            </>
          }
        >
          <p className="advisory__failed">
            <Icon name="alert" size={15} />
            <span>{failureText(search)}</span>
          </p>
          {search.failure_kind === "rate_limited" && !older ? null : (
            <>
              <Sends />
              {enabled ? button(again ?? "Try again") : null}
            </>
          )}
        </AdvisoryPanel>
        {findProblem}
      </div>
    );
  }

  const ranAt = search.completed_at ? (
    <When value={search.completed_at} />
  ) : undefined;
  return (
    <div className="literature" aria-live="polite">
      <AdvisoryPanel
        {...shared}
        ranOnRevision={search.version_number}
        ranAt={ranAt}
        outOfDate={
          older ? (
            <>
              Out of date: the proposal changed in <Rev n={reference.number} />{" "}
              after this search ran.
            </>
          ) : undefined
        }
      >
        {older && enabled ? (
          <>
            <Sends />
            {button(again)}
          </>
        ) : null}
        <Source search={search} />
        {search.works.length > 0 ? (
          <Works works={search.works} />
        ) : (
          <>
            <p>
              OpenAlex found no published works for this title and keywords.
              More specific keywords may help.
            </p>
            {older || !enabled ? null : (
              <>
                <Sends />
                {button("Search again")}
              </>
            )}
          </>
        )}
      </AdvisoryPanel>
      {findProblem}
    </div>
  );
}

/** Beside the panel: where the results came from, what was sent, and reuse. */
export function LiteratureAbout({ proposalId }: { proposalId: string }) {
  const literature = useLiterature(proposalId);
  const search = literature.data?.search;
  if (!search || search.status !== "completed") return null;
  const shown = search.works.length;
  const total = search.total_results ?? shown;
  return (
    <section className="panel" aria-labelledby="about-literature">
      <div className="panel__head">
        <h2 id="about-literature" className="panel__title">
          About this search
        </h2>
      </div>
      <div className="panel__body literature-about">
        <dl className="facts">
          <dt>Source</dt>
          <dd>
            {search.provider.name}{" "}
            <span className="mono muted">
              {search.provider.adapter_version}
            </span>
          </dd>
          <dt>Sent</dt>
          <dd>This revision's title and keywords, nothing else</dd>
          <dt>Searched</dt>
          <dd>
            <ExactTime value={search.completed_at ?? search.requested_at} />
          </dd>
          <dt>Results</dt>
          <dd>
            {total > shown
              ? `The ${shown} most relevant of ${total.toLocaleString("en")} matches`
              : `${shown} ${shown === 1 ? "match" : "matches"}`}
          </dd>
        </dl>
        <p className="muted">
          Searching again with the same title and keywords within 7 days shows
          this result instead of asking OpenAlex again.
        </p>
      </div>
    </section>
  );
}
