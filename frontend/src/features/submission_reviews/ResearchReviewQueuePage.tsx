import { Link } from "react-router-dom";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { PageHeader } from "../../ui/PageHeader";
import { EmptyState, ProblemNotice, Skeleton } from "../../ui/States";
import { ExactTime, Rev } from "../../ui/When";
import {
  isFiltered,
  NO_FILTER,
  useResearchFilter,
  useSemesters,
} from "../semesters/filters";
import {
  ResearchChips,
  ResearchFilterBar,
} from "../semesters/ResearchFilterBar";
import { useReviews } from "./queries";

const STATUS = {
  OPEN: { label: "Open", tone: "attention" as const },
  ESCALATED: { label: "Escalated", tone: "danger" as const },
  DECIDED: { label: "Decided", tone: "success" as const },
};

export function ResearchReviewQueuePage() {
  const [filter, setFilter] = useResearchFilter();
  const reviews = useReviews(filter);
  const semesters = useSemesters();
  const semesterOf = (id: string | null) =>
    semesters.data?.items.find((semester) => semester.id === id) ?? null;
  const items = reviews.data?.items ?? [];
  return (
    <div className="page">
      <PageHeader
        title="Research review queue"
        description="Exact submitted versions assigned to your active review role"
      />
      <ResearchFilterBar filter={filter} onChange={setFilter}>
        {reviews.isSuccess ? (
          <span>
            {items.length === 1
              ? "1 submission"
              : `${items.length} submissions`}
          </span>
        ) : null}
      </ResearchFilterBar>
      {reviews.isPending ? (
        <Skeleton label="Loading research reviews…" rows={3} />
      ) : null}
      {reviews.isError ? (
        <ProblemNotice
          variant="page"
          title="The review queue couldn't be loaded"
          error={reviews.error}
          fallback="Try again in a moment."
          onRetry={() => void reviews.refetch()}
        />
      ) : null}
      {reviews.isSuccess && items.length === 0 && isFiltered(filter) ? (
        <EmptyState
          icon="search"
          title="No submissions match these filters"
          actions={
            <Button onClick={() => setFilter(NO_FILTER)}>
              Show every research type and semester
            </Button>
          }
        >
          <p>Choose another research type or semester.</p>
        </EmptyState>
      ) : null}
      {reviews.isSuccess && items.length === 0 && !isFiltered(filter) ? (
        <EmptyState icon="doc" title="No research submissions need review">
          <p>
            Submitted versions appear here when your current assignment gives
            access.
          </p>
        </EmptyState>
      ) : null}
      {items.length > 0 ? (
        <div className="rows rows--research-reviews">
          <div className="rows__head" aria-hidden="true">
            <span>Research work</span>
            <span>Exact file</span>
            <span>Status</span>
            <span>Submitted</span>
          </div>
          <ul
            className="rows__list"
            aria-label="Research submissions to review"
          >
            {items.map((item) => {
              const standing = STATUS[item.status];
              return (
                <li className="rows__row research-review-row" key={item.id}>
                  <div className="research-review-row__work">
                    <strong>{item.research_work.title}</strong>
                    <span className="research-review-row__meta">
                      <span>{item.workflow.stage.replaceAll("_", " ")}</span>
                      <ResearchChips
                        researchType={item.research_work.research_type}
                        semester={semesterOf(item.research_work.semester_id)}
                      />
                    </span>
                  </div>
                  <div className="research-review-row__file">
                    <span>{item.source_version.filename}</span>
                    <span className="muted">
                      <Rev n={item.source_version.version_number} /> · checksum{" "}
                      {item.source_version.sha256.slice(0, 12)}…
                    </span>
                  </div>
                  <Badge tone={standing.tone}>{standing.label}</Badge>
                  <div className="research-review-row__action">
                    <ExactTime value={item.source_version.submitted_at} />
                    <Button asChild size="sm" variant="primary">
                      <Link to={`/research-reviews/${item.id}`}>
                        Review evidence
                      </Link>
                    </Button>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
