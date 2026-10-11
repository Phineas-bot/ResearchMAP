import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";

import { Button } from "../../ui/Button";
import { Field, SelectInput } from "../../ui/Field";
import { PageHeader } from "../../ui/PageHeader";
import { EmptyState, Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { ExactTime } from "../../ui/When";
import type { Me } from "../identity/api";
import { describeScope } from "../identity/navigation";
import { RESEARCH_TYPE_LABELS } from "../proposals/api";
import {
  type CoverageDimension,
  type CoverageFilters,
  type CoverageRequest,
  coverageKeys,
  getCoverage,
  getCoverageDrillDown,
} from "./api";

const DIMENSIONS: Array<{ value: CoverageDimension; label: string }> = [
  { value: "recorded_year", label: "Recorded year" },
  { value: "semester", label: "Semester" },
  { value: "department", label: "Department" },
  { value: "research_type", label: "Research type" },
  { value: "workflow_status", label: "Workflow status" },
  { value: "research_area", label: "Verified research area" },
  { value: "technology", label: "Verified technology" },
  { value: "publication_status", label: "Publication status" },
];

const FILTERS: Array<{
  key: keyof CoverageFilters;
  dimension: CoverageDimension;
  label: string;
}> = [
  { key: "recorded_year", dimension: "recorded_year", label: "Year" },
  { key: "semester", dimension: "semester", label: "Semester" },
  { key: "department_id", dimension: "department", label: "Department" },
  { key: "research_type", dimension: "research_type", label: "Research type" },
  {
    key: "workflow_status",
    dimension: "workflow_status",
    label: "Workflow status",
  },
  { key: "research_area", dimension: "research_area", label: "Research area" },
  { key: "technology", dimension: "technology", label: "Technology" },
  {
    key: "publication_status",
    dimension: "publication_status",
    label: "Publication status",
  },
];

function dimensionOf(value: string | null): CoverageDimension {
  return DIMENSIONS.some((item) => item.value === value)
    ? (value as CoverageDimension)
    : "recorded_year";
}

function titleOf(dimension: CoverageDimension) {
  return (
    DIMENSIONS.find((item) => item.value === dimension)?.label ?? dimension
  );
}

export function CoveragePage({ me }: { me: Me }) {
  const [params, setParams] = useSearchParams();
  const dimension = dimensionOf(params.get("dimension"));
  const request: CoverageRequest = { dimension };
  for (const filter of FILTERS) {
    const value = params.get(filter.key);
    if (value) request[filter.key] = value;
  }
  const selectedBucket = params.get("bucket") ?? "";
  const summary = useQuery({
    queryKey: coverageKeys.summary(request),
    queryFn: ({ signal }) => getCoverage(request, signal),
  });
  const drillDown = useQuery({
    queryKey: coverageKeys.drillDown(request, selectedBucket),
    queryFn: ({ signal }) =>
      getCoverageDrillDown(request, selectedBucket, signal),
    enabled: Boolean(selectedBucket),
  });
  const scope = me.active_role
    ? describeScope(me.active_role)
    : "Authorized scope";

  const change = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== "bucket") next.delete("bucket");
    setParams(next);
  };

  return (
    <div className="page coverage-page">
      <PageHeader
        title="Research coverage"
        description={`${scope} · descriptive patterns in research your active role can see`}
      />

      <section
        className="panel coverage-controls"
        aria-labelledby="coverage-controls-title"
      >
        <div className="coverage-controls__heading">
          <div>
            <h2 id="coverage-controls-title">Explore recorded coverage</h2>
            <p className="muted">
              Choose one grouping and narrow only with visible values.
            </p>
          </div>
          {params.size > 1 ? (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setParams({ dimension })}
            >
              Clear filters
            </Button>
          ) : null}
        </div>
        <div className="coverage-controls__fields">
          <Field id="coverage-dimension" label="Group by">
            <SelectInput
              value={dimension}
              onChange={(event) => change("dimension", event.target.value)}
            >
              {DIMENSIONS.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </SelectInput>
          </Field>
          {summary.data
            ? FILTERS.map((filter) => (
                <Field
                  key={filter.key}
                  id={`coverage-${filter.key}`}
                  label={filter.label}
                >
                  <SelectInput
                    value={params.get(filter.key) ?? ""}
                    onChange={(event) => change(filter.key, event.target.value)}
                  >
                    <option value="">All visible</option>
                    {(summary.data.filter_options[filter.dimension] ?? []).map(
                      (option) => (
                        <option key={option.key} value={option.key}>
                          {option.label}
                        </option>
                      ),
                    )}
                  </SelectInput>
                </Field>
              ))
            : null}
        </div>
      </section>

      {summary.isPending ? (
        <Skeleton label="Loading research coverage…" rows={5} />
      ) : null}
      {summary.isError ? (
        <ProblemNotice
          variant="page"
          error={summary.error}
          title="Research coverage couldn't be loaded"
          fallback="The authorized coverage view is unavailable. Try again in a moment."
          onRetry={() => void summary.refetch()}
        />
      ) : null}
      {summary.data?.buckets.length === 0 ? (
        <EmptyState
          icon="search"
          title="No recorded research matches these filters"
        >
          <p>
            Clear a filter or choose another grouping. Hidden research is never
            counted.
          </p>
        </EmptyState>
      ) : null}

      {summary.data && summary.data.buckets.length > 0 ? (
        <div className="coverage-layout">
          <section
            className="panel coverage-results"
            aria-labelledby="coverage-results-title"
          >
            <div className="coverage-results__heading">
              <div>
                <p className="eyebrow">{summary.data.metric.name}</p>
                <h2 id="coverage-results-title">
                  By {titleOf(dimension).toLowerCase()}
                </h2>
              </div>
              <div className="coverage-total">
                <span className="coverage-total__value">
                  {summary.data.population_total ?? "Withheld"}
                </span>
                <span className="muted">authorized total</span>
              </div>
            </div>
            <div className="coverage-rows">
              <div className="coverage-rows__head" aria-hidden="true">
                <span>{titleOf(dimension)}</span>
                <span>Recorded works</span>
                <span>Details</span>
              </div>
              <ul
                aria-label={`Research coverage by ${titleOf(dimension).toLowerCase()}`}
              >
                {summary.data.buckets.map((bucket) => (
                  <li key={bucket.key} className="coverage-row">
                    <span>{bucket.label}</span>
                    <span className="num">
                      {bucket.count ?? <span className="muted">Withheld</span>}
                    </span>
                    <span>
                      {bucket.drill_down_available ? (
                        <Button
                          variant="ghost"
                          size="sm"
                          aria-pressed={selectedBucket === bucket.key}
                          onClick={() => change("bucket", bucket.key)}
                        >
                          View works
                        </Button>
                      ) : (
                        <span className="muted">Too small to display</span>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
            <p className="coverage-provenance muted">
              {summary.data.metric.definition} Source: PostgreSQL. As of{" "}
              <ExactTime value={summary.data.as_of} />.
            </p>
          </section>

          <aside
            className="panel coverage-detail"
            aria-labelledby="coverage-detail-title"
          >
            <h2 id="coverage-detail-title">Visible research works</h2>
            {!selectedBucket ? (
              <p className="muted">
                Choose View works beside a displayed count.
              </p>
            ) : null}
            {drillDown.isPending && selectedBucket ? (
              <Skeleton label="Loading visible research works…" rows={3} />
            ) : null}
            {drillDown.isError ? (
              <ProblemNotice
                error={drillDown.error}
                fallback="This coverage slice could not be loaded."
                onRetry={() => void drillDown.refetch()}
              />
            ) : null}
            {drillDown.data ? (
              <>
                <p>
                  <strong>{drillDown.data.bucket.label}</strong>
                  <span className="muted"> · {drillDown.data.total} works</span>
                </p>
                <ul className="coverage-detail__list">
                  {drillDown.data.items.map((item) => (
                    <li key={item.research_work_id}>
                      <Link to={item.research_work_url}>{item.title}</Link>
                      <span className="muted">
                        {RESEARCH_TYPE_LABELS[
                          item.research_type as keyof typeof RESEARCH_TYPE_LABELS
                        ] ?? item.research_type}
                        {" · "}
                        {item.department_name} · {item.recorded_year}
                      </span>
                    </li>
                  ))}
                </ul>
              </>
            ) : null}
          </aside>
        </div>
      ) : null}

      {summary.data ? (
        <Notice tone="info" title="Interpret these counts carefully">
          <p>{summary.data.interpretation}</p>
          <p>
            {summary.data.metric.missing_data} Groups smaller than{" "}
            {summary.data.suppression_policy.minimum_group_size} are withheld,
            with a second group withheld where needed to prevent subtraction.
          </p>
        </Notice>
      ) : null}
    </div>
  );
}
