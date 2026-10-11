import { Link } from "react-router-dom";

import { StatusBadge } from "../../ui/Badge";
import { cx } from "../../ui/cx";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { ExactTime, Rev, When } from "../../ui/When";
import {
  type ProposalDetail,
  RESEARCH_TYPE_LABELS,
  type RevisionContent as Content,
} from "./api";
import { isNotFound } from "./queries";
import { semesterLabel } from "../semesters/api";
import { visibilityOf } from "./visibility";

/** Status, type, department and who can see the proposal (design rule 6). */
export function ProposalMeta({
  proposal,
  editing = false,
}: {
  proposal: ProposalDetail;
  editing?: boolean;
}) {
  const visibility = visibilityOf(proposal.status);
  return (
    <>
      <StatusBadge status={proposal.status} />
      <span>
        {RESEARCH_TYPE_LABELS[proposal.research_type]} ·{" "}
        {proposal.department.name}
        {proposal.semester ? ` · ${semesterLabel(proposal.semester)}` : null}
      </span>
      <span className="meta-item">
        <Icon name={visibility.icon} size={14} />
        <span>
          {editing ? "Editing " : null}
          <Rev
            n={
              proposal.submitted_version_number ??
              proposal.current_version_number
            }
          />
          {editing ? null : proposal.submitted_at ? (
            <>
              {" "}
              submitted <When value={proposal.submitted_at} />
            </>
          ) : (
            <>
              {" "}
              saved <When value={proposal.updated_at} />
            </>
          )}
          {" · "}
          {visibility.sentence}
        </span>
      </span>
    </>
  );
}

/** A revision's content. Long text uses the writing style (design rule 4). */
export function RevisionContent({
  revision,
  showTitle = false,
}: {
  revision: Content;
  showTitle?: boolean;
}) {
  return (
    <div className="revision">
      {showTitle ? (
        <section className="revision__section">
          <h2 className="revision__label">Title</h2>
          <p className="revision__writing">{revision.title}</p>
        </section>
      ) : null}
      <section className="revision__section">
        <h2 className="revision__label">Abstract</h2>
        {revision.abstract ? (
          <p className="revision__writing">{revision.abstract}</p>
        ) : (
          <p className="muted">Not provided</p>
        )}
      </section>
      <section className="revision__section">
        <h2 className="revision__label">Keywords</h2>
        {revision.keywords.length ? (
          <ul className="chips" aria-label="Keywords">
            {revision.keywords.map((keyword) => (
              <li className="chip" key={keyword}>
                {keyword}
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">None</p>
        )}
      </section>
      <section className="revision__section">
        <h2 className="revision__label">Methodology summary</h2>
        {revision.methodology_summary ? (
          <p className="revision__writing">{revision.methodology_summary}</p>
        ) : (
          <p className="muted">Not provided</p>
        )}
      </section>
    </div>
  );
}

/** Every revision with its exact timestamp (design rule 2). */
export function FullHistory({ proposal }: { proposal: ProposalDetail }) {
  const newest = [...proposal.revisions].sort(
    (a, b) => b.version_number - a.version_number,
  );
  return (
    <ol className="history">
      {newest.map((revision) => {
        const current =
          revision.version_number === proposal.current_version_number;
        return (
          <li className="history__item" key={revision.id}>
            <span
              className={cx("rev-chip", current && "rev-chip--current")}
              aria-hidden="true"
            >
              r{revision.version_number}
            </span>
            <div className="history__text">
              <span className="history__title">
                <span className="visually-hidden">
                  Revision {revision.version_number}:{" "}
                </span>
                {revision.title}
              </span>
              <span className="history__meta">
                Saved <ExactTime value={revision.created_at} />
                {current ? " · current revision" : null}
              </span>
            </div>
            {current ? null : (
              <Link
                to={`/proposals/${proposal.id}/revisions/${revision.id}`}
                className="link-quiet history__link"
              >
                View <Rev n={revision.version_number} />
              </Link>
            )}
          </li>
        );
      })}
    </ol>
  );
}

export function PageLoading({ label }: { label: string }) {
  return (
    <div className="page">
      <Skeleton label={label} rows={4} variant="text" />
    </div>
  );
}

/** Missing and forbidden proposals look the same, so nothing leaks. */
export function ProposalUnavailable({
  error,
  back = { label: "Proposals", to: "/proposals" },
}: {
  error: unknown;
  back?: { label: string; to: string };
}) {
  return (
    <div className="page">
      <PageHeader breadcrumb={[back]} title="Proposal unavailable" />
      {isNotFound(error) ? (
        <Notice tone="warning" role="alert" title="Proposal not found.">
          It may not exist, or it is not available to your active role.
        </Notice>
      ) : (
        <ProblemNotice
          variant="page"
          error={error}
          title="The proposal couldn't be loaded"
          fallback="Check your connection, then try again."
        />
      )}
    </div>
  );
}
