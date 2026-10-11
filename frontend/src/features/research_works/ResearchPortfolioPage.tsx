import { Link, useSearchParams } from "react-router-dom";

import { StatusBadge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { PageHeader } from "../../ui/PageHeader";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { EmptyState, ProblemNotice, Skeleton } from "../../ui/States";
import { When } from "../../ui/When";
import type { Me } from "../identity/api";
import { describeScope } from "../identity/navigation";
import { isFiltered, NO_FILTER, useResearchFilter } from "../semesters/filters";
import {
  ResearchChips,
  ResearchFilterBar,
} from "../semesters/ResearchFilterBar";
import type { PortfolioItem, PortfolioMember, ViewKey } from "./api";
import { RESPONSIBLE_CAPTION } from "./labels";
import { usePortfolio, useSummary } from "./queries";

/** What an empty view says. It reads the same whether nothing exists or nothing is visible. */
const EMPTY: Record<ViewKey, string> = {
  mine: "You have no research works yet. One starts when a proposal is approved.",
  assigned: "No research works are assigned to you.",
  department: "Your department has no research works yet.",
  faculty: "Your faculty has no research works yet.",
  waiting: "Nothing is waiting for you.",
  unassigned: "Every research work has the supervisor or examiner it needs.",
  ready_to_archive: "No completed research works are waiting to be archived.",
  archival: "No research works are completed or archived yet.",
};

function Member({
  label,
  member,
}: {
  label: string;
  member: PortfolioMember | null;
}) {
  if (!member) return null;
  return (
    <span>
      {label}: {member.display_name}
      {member.eligible === false ? (
        <span className="portfolio-row__warning"> (no longer eligible)</span>
      ) : null}
    </span>
  );
}

function waitingOn(item: PortfolioItem): string {
  const responsible = item.waiting_for.responsible;
  if (responsible === null) return "No further steps";
  if (item.waiting_for.awaiting_assignment) {
    return responsible === "examiner"
      ? "Awaiting an examiner"
      : "Awaiting a supervisor";
  }
  if (responsible === "owner") return item.owner.display_name;
  if (responsible === "supervisor" && item.supervisor)
    return item.supervisor.display_name;
  if (responsible === "examiner" && item.examiner)
    return item.examiner.display_name;
  return RESPONSIBLE_CAPTION[responsible];
}

function Row({ item }: { item: PortfolioItem }) {
  return (
    <li className="rows__row portfolio-row">
      <div className="portfolio-row__title">
        <Link to={`/research-works/${item.id}`} className="queue-row__link">
          {item.title}
        </Link>
        <span className="queue-row__meta">
          <span>{item.owner.display_name}</span>
          <ResearchChips
            researchType={item.research_type}
            semester={item.semester}
          />
        </span>
      </div>
      <div className="portfolio-row__stage">
        <span className="visually-hidden">Stage: </span>
        <span>{item.current_stage.name}</span>
        <StatusBadge status={item.status} />
      </div>
      <div className="portfolio-row__waiting">
        <span className="visually-hidden">Waiting on: </span>
        <span
          className={
            item.waiting_for.awaiting_assignment
              ? "portfolio-row__warning"
              : undefined
          }
        >
          {waitingOn(item)}
        </span>
        <span className="muted">
          Moved <When value={item.updated_at} />
        </span>
      </div>
      <div className="portfolio-row__team">
        <span className="visually-hidden">Team: </span>
        <Member label="Supervisor" member={item.supervisor} />
        <Member label="Examiner" member={item.examiner} />
        {!item.supervisor && !item.examiner ? (
          <span className="muted">None assigned</span>
        ) : null}
      </div>
    </li>
  );
}

/**
 * The active role's views of ResearchWorks, each with its count. The count on a tab is
 * the total of the list under it; both come from the same authorized query.
 */
export function ResearchPortfolioPage({ me }: { me: Me }) {
  const [params, setParams] = useSearchParams();
  const [filter, setFilter] = useResearchFilter();
  const summary = useSummary(filter);
  const views = summary.data ?? [];
  const requested = params.get("view");
  const view =
    views.find((item) => item.key === requested)?.key ?? views[0]?.key ?? null;
  const list = usePortfolio(view, filter);
  const scope = me.active_role ? describeScope(me.active_role) : "";
  const label =
    views.find((item) => item.key === view)?.label ?? "Research works";

  return (
    <div className="page">
      <PageHeader
        title={
          me.capabilities.includes("workspace.research")
            ? "Research"
            : "Research portfolio"
        }
        description={`${scope} · the research works your active role can see`}
      />
      {summary.isPending ? (
        <Skeleton label="Loading your views…" rows={1} />
      ) : null}
      {summary.isError ? (
        <ProblemNotice
          variant="page"
          error={summary.error}
          title="Your research works couldn't be loaded"
          fallback="Nothing was changed. Try again in a moment."
          onRetry={() => void summary.refetch()}
        />
      ) : null}
      {summary.isSuccess && views.length === 0 ? (
        <EmptyState icon="info" title="Your active role has no research works">
          <p>Switch to another role you hold to see its research works.</p>
        </EmptyState>
      ) : null}
      {view ? (
        <>
          <SegmentedControl
            label="View"
            value={view}
            onValueChange={(next) =>
              setParams((current) => {
                const updated = new URLSearchParams(current);
                updated.set("view", next);
                return updated;
              })
            }
            options={views.map((item) => ({
              value: item.key,
              label: item.label,
              count: item.count,
            }))}
          />
          <ResearchFilterBar filter={filter} onChange={setFilter}>
            {list.isSuccess ? (
              <span>
                {list.data.total === 1
                  ? "1 research work"
                  : `${list.data.total} research works`}
              </span>
            ) : null}
          </ResearchFilterBar>
          {list.isPending ? (
            <Skeleton label="Loading research works…" rows={3} />
          ) : null}
          {list.isError ? (
            <ProblemNotice
              variant="page"
              error={list.error}
              title="This list couldn't be loaded"
              fallback="Nothing was changed. Try again in a moment."
              onRetry={() => void list.refetch()}
            />
          ) : null}
          {list.isSuccess &&
          list.data.items.length === 0 &&
          isFiltered(filter) ? (
            <EmptyState
              icon="search"
              title="No research works match these filters"
              actions={
                <Button onClick={() => setFilter(NO_FILTER)}>
                  Show every research type and semester
                </Button>
              }
            >
              <p>Choose another research type or semester.</p>
            </EmptyState>
          ) : null}
          {list.isSuccess &&
          list.data.items.length === 0 &&
          !isFiltered(filter) ? (
            <EmptyState icon="doc" title={`${label}: none`}>
              <p>{EMPTY[view]}</p>
            </EmptyState>
          ) : null}
          {list.isSuccess && list.data.items.length > 0 ? (
            <>
              <div className="rows rows--portfolio">
                <div className="rows__head" aria-hidden="true">
                  <span>Research work</span>
                  <span>Stage</span>
                  <span>Waiting on</span>
                  <span>Supervisor and examiner</span>
                </div>
                <ul className="rows__list" aria-label={label}>
                  {list.data.items.map((item) => (
                    <Row key={item.id} item={item} />
                  ))}
                </ul>
              </div>
              {list.data.total > list.data.items.length ? (
                <p className="muted">
                  Showing {list.data.items.length} of {list.data.total} research
                  works.
                </p>
              ) : null}
            </>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
