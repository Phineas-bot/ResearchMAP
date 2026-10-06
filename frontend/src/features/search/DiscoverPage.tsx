import { zodResolver } from "@hookform/resolvers/zod";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { type FormEvent, useEffect } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { z } from "zod";

import { Badge, StatusBadge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { Field } from "../../ui/Field";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { EmptyState, Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { RelatedWorkExplanation } from "../ai_assistance/RelatedWorkExplanation";
import { RESEARCH_TYPE_LABELS } from "../proposals/api";
import {
  type SearchFacet,
  type SearchRequest,
  getAreaGraph,
  getLineage,
  getRelatedWork,
  searchKeys,
  searchResearch,
} from "./api";

const schema = z.object({
  query: z
    .string()
    .trim()
    .min(2, "Enter at least 2 characters.")
    .max(200, "Use 200 characters or fewer."),
});
type Values = z.infer<typeof schema>;

export function GlobalSearch() {
  const navigate = useNavigate();
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const query = String(
      new FormData(event.currentTarget).get("query") ?? "",
    ).trim();
    if (query.length >= 2 && query.length <= 200) {
      navigate(`/discover?q=${encodeURIComponent(query)}`);
    }
  };
  return (
    <form className="global-search" noValidate role="search" onSubmit={submit}>
      <label className="visually-hidden" htmlFor="global-research-search">
        Search institutional research
      </label>
      <Icon name="search" size={16} />
      <input
        id="global-research-search"
        className="input"
        type="search"
        name="query"
        minLength={2}
        maxLength={200}
        placeholder="Search research"
      />
      <button type="submit" className="visually-hidden">
        Search
      </button>
    </form>
  );
}

function toggle(values: string[], value: string): string[] {
  return values.includes(value)
    ? values.filter((item) => item !== value)
    : [...values, value];
}

function Facets({
  title,
  name,
  facets,
  selected,
  onChange,
}: {
  title: string;
  name: string;
  facets: SearchFacet[];
  selected: string[];
  onChange: (next: string[]) => void;
}) {
  if (facets.length === 0) return null;
  return (
    <fieldset className="discover-facets">
      <legend>{title}</legend>
      {facets.map((facet) => (
        <label key={facet.value}>
          <input
            type="checkbox"
            name={name}
            value={facet.value}
            checked={selected.includes(facet.value)}
            onChange={() => onChange(toggle(selected, facet.value))}
          />
          <span>{facet.label}</span>
          <span className="num muted">{facet.count}</span>
        </label>
      ))}
    </fieldset>
  );
}

function SearchResultCard({
  result,
  selected,
  onExplore,
}: {
  result: SearchPageResult;
  selected: boolean;
  onExplore: () => void;
}) {
  return (
    <li
      className={`panel discover-result${selected ? " discover-result--selected" : ""}`}
    >
      <div className="discover-result__head">
        <div>
          <Link to={result.research_work_url}>{result.title}</Link>
          <p className="muted">
            {RESEARCH_TYPE_LABELS[
              result.research_type as keyof typeof RESEARCH_TYPE_LABELS
            ] ?? result.research_type}
            {" · "}
            {result.department_name}
          </p>
        </div>
        <StatusBadge status={result.status} />
      </div>
      <p>{result.snippet || "No authorized preview is available."}</p>
      <div className="discover-result__evidence">
        <span className="muted">Matched</span>
        {result.matched_fields.length ? (
          result.matched_fields.map((field) => (
            <Badge key={field} tone="neutral">
              {field}
            </Badge>
          ))
        ) : (
          <Badge tone="info">Semantic relevance</Badge>
        )}
      </div>
      <Button
        size="sm"
        variant={selected ? "primary" : "secondary"}
        aria-pressed={selected}
        onClick={onExplore}
      >
        {selected ? "Relationships selected" : "Explore relationships"}
      </Button>
    </li>
  );
}

type SearchPageResult = Awaited<
  ReturnType<typeof searchResearch>
>["items"][number];

function relationshipLabel(value: string) {
  return value.toLowerCase().replaceAll("_", " ");
}

function RelationshipPanel({
  work,
  areaId,
  onArea,
  onClose,
}: {
  work: SearchPageResult;
  areaId: string;
  onArea: (areaId: string) => void;
  onClose: () => void;
}) {
  const related = useQuery({
    queryKey: searchKeys.related(work.research_work_id),
    queryFn: ({ signal }) => getRelatedWork(work.research_work_id, signal),
  });
  const lineage = useQuery({
    queryKey: searchKeys.lineage(work.research_work_id),
    queryFn: ({ signal }) => getLineage(work.research_work_id, signal),
  });
  const area = useQuery({
    queryKey: searchKeys.area(areaId),
    queryFn: ({ signal }) => getAreaGraph(areaId, signal),
    enabled: Boolean(areaId),
  });
  const nodes = new Map(
    lineage.data?.nodes.map((node) => [node.research_work_id, node]) ?? [],
  );

  return (
    <aside
      className="panel discover-detail"
      aria-labelledby="discover-detail-title"
    >
      <div className="discover-detail__head">
        <div>
          <p className="eyebrow">Selected research</p>
          <h2 id="discover-detail-title">{work.title}</h2>
        </div>
        <Button size="sm" variant="ghost" onClick={onClose}>
          Close
        </Button>
      </div>
      <p className="muted">
        Every relationship below is restricted to research your active role can
        open.
      </p>

      {lineage.isPending || related.isPending ? (
        <Skeleton label="Loading relationships…" rows={3} />
      ) : null}
      {lineage.isError ? (
        <ProblemNotice
          error={lineage.error}
          fallback="Lineage could not be loaded."
          onRetry={() => void lineage.refetch()}
        />
      ) : null}
      {related.isError ? (
        <ProblemNotice
          error={related.error}
          fallback="Related research could not be loaded."
          onRetry={() => void related.refetch()}
        />
      ) : null}

      {lineage.data ? (
        <section aria-labelledby="lineage-title">
          <div className="discover-detail__section-head">
            <h3 id="lineage-title">Lineage</h3>
            <span className="muted">Verified relationships</span>
          </div>
          {lineage.data.edges.length ? (
            <>
              <div className="lineage-visual" aria-hidden="true">
                <span className="lineage-visual__node">{work.title}</span>
                {lineage.data.edges.map((edge) => {
                  const otherId =
                    edge.source_id === work.research_work_id
                      ? edge.target_id
                      : edge.source_id;
                  return (
                    <div
                      className="lineage-visual__step"
                      key={`${edge.relationship_type}-${otherId}`}
                    >
                      <span>{relationshipLabel(edge.relationship_type)}</span>
                      <span className="lineage-visual__node">
                        {nodes.get(otherId)?.title ?? "Authorized research"}
                      </span>
                    </div>
                  );
                })}
              </div>
              <ol className="relationship-list" aria-label="Lineage as a list">
                {lineage.data.edges.map((edge) => {
                  const otherId =
                    edge.source_id === work.research_work_id
                      ? edge.target_id
                      : edge.source_id;
                  const node = nodes.get(otherId);
                  if (!node) return null;
                  return (
                    <li key={`${edge.relationship_type}-${otherId}`}>
                      <Link to={node.research_work_url}>{node.title}</Link>
                      <span className="muted">
                        {relationshipLabel(edge.relationship_type)} ·{" "}
                        {relationshipLabel(edge.basis)}
                      </span>
                      <Badge tone="success">Recorded</Badge>
                    </li>
                  );
                })}
              </ol>
            </>
          ) : (
            <p className="muted">
              No verified lineage is recorded for this work.
            </p>
          )}
          {lineage.data.areas.length ? (
            <div className="discover-areas">
              <span className="muted">Research areas</span>
              {lineage.data.areas.map((item) => (
                <Button
                  key={item.research_area_id}
                  size="sm"
                  variant={
                    areaId === item.research_area_id ? "primary" : "secondary"
                  }
                  onClick={() => onArea(item.research_area_id)}
                >
                  {item.name}
                </Button>
              ))}
            </div>
          ) : null}
        </section>
      ) : null}

      {areaId ? (
        <section aria-labelledby="area-graph-title">
          <h3 id="area-graph-title">Research area</h3>
          {area.isPending ? (
            <Skeleton label="Loading research area…" rows={2} />
          ) : null}
          {area.isError ? (
            <ProblemNotice
              error={area.error}
              fallback="The research area could not be loaded."
              onRetry={() => void area.refetch()}
            />
          ) : null}
          {area.data ? (
            <>
              <p>
                <strong>{area.data.area.name}</strong>
                <span className="muted">
                  {" "}
                  · {area.data.total} visible works
                </span>
              </p>
              <ol
                className="relationship-list"
                aria-label="Research area works"
              >
                {area.data.nodes.map((node) => (
                  <li key={node.research_work_id}>
                    <Link to={node.research_work_url}>{node.title}</Link>
                    <span className="muted">{node.department_name}</span>
                  </li>
                ))}
              </ol>
            </>
          ) : null}
        </section>
      ) : null}

      {related.data ? (
        <section aria-labelledby="related-title">
          <div className="discover-detail__section-head">
            <h3 id="related-title">Related work</h3>
            <span className="muted">{related.data.total} visible</span>
          </div>
          {related.data.items.length ? (
            <ol className="relationship-list">
              {related.data.items.map((item) => (
                <li key={item.research_work_id}>
                  <Link to={item.research_work_url}>{item.title}</Link>
                  <span className="muted">
                    {relationshipLabel(item.relationship.basis)}
                  </span>
                  <Badge
                    tone={
                      item.relationship.kind === "RECORDED" ? "success" : "info"
                    }
                  >
                    {item.relationship.kind === "RECORDED"
                      ? "Recorded"
                      : "Suggested"}
                  </Badge>
                  {item.snippet ? <p>{item.snippet}</p> : null}
                  <RelatedWorkExplanation
                    workId={work.research_work_id}
                    relatedWorkId={item.research_work_id}
                    relatedTitle={item.title}
                  />
                </li>
              ))}
            </ol>
          ) : (
            <p className="muted">No authorized related work is available.</p>
          )}
        </section>
      ) : null}
    </aside>
  );
}

/** Why results match words only, in the terms of the real cause (RM-096). */
function keywordOnly(reason: string | null): { title: string; detail: string } {
  switch (reason) {
    case "model_unavailable":
      return {
        title: "Search by meaning is unavailable",
        detail:
          "The search model couldn't be loaded, so results match your words only. Tell the system administrator.",
      };
    case "no_authorized_index":
      return {
        title: "Search by meaning isn't available yet",
        detail:
          "Nothing you can see has been indexed for meaning yet, so results match your words only.",
      };
    default:
      return {
        title: "Search by meaning is limited for now",
        detail:
          "Some research you can see is still being indexed, so results match your words only until indexing finishes.",
      };
  }
}

export function DiscoverPage() {
  const [params, setParams] = useSearchParams();
  const query = params.get("q") ?? "";
  const researchTypes = params.getAll("research_type");
  const departmentIds = params.getAll("department_id");
  const selectedWorkId = params.get("work") ?? "";
  const selectedAreaId = params.get("area") ?? "";
  const request: SearchRequest = { query, researchTypes, departmentIds };
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { query },
    shouldFocusError: false,
  });
  useEffect(() => form.reset({ query }), [form, query]);
  const enabled = query.trim().length >= 2;
  const results = useInfiniteQuery({
    queryKey: searchKeys.query(request),
    queryFn: ({ pageParam, signal }) =>
      searchResearch(request, pageParam, signal),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled,
  });
  const first = results.data?.pages[0];
  const items = results.data?.pages.flatMap((page) => page.items) ?? [];
  const selectedWork = items.find(
    (item) => item.research_work_id === selectedWorkId,
  );

  const applyFilters = (types: string[], departments: string[]) => {
    const next = new URLSearchParams({ q: query });
    for (const value of types) next.append("research_type", value);
    for (const value of departments) next.append("department_id", value);
    setParams(next);
  };

  return (
    <div className="page discover-page">
      <PageHeader
        title="Discover research"
        description="Search only the institutional research your active role is allowed to see"
      />
      <form
        className="discover-search"
        noValidate
        role="search"
        onSubmit={form.handleSubmit((values) =>
          setParams({ q: values.query.trim() }),
        )}
      >
        <Field
          id="discover-query"
          label="Search research"
          error={form.formState.errors.query?.message}
        >
          <input
            className="input"
            type="search"
            placeholder="Title, abstract, keyword or document text"
            {...form.register("query")}
          />
        </Field>
        <Button type="submit" variant="primary">
          Search
        </Button>
      </form>
      <p className="meta-item muted discover-visibility">
        <Icon name="lock" size={14} />
        Results, counts, filters and previews include only research you are
        allowed to see.
      </p>

      {!enabled ? (
        <EmptyState icon="search" title="Search institutional research">
          <p>Enter a title, topic, method or keyword to begin.</p>
        </EmptyState>
      ) : null}
      {results.isPending ? (
        <Skeleton label="Searching research…" rows={4} />
      ) : null}
      {results.isError ? (
        <ProblemNotice
          variant="page"
          error={results.error}
          title="Research search couldn't be loaded"
          fallback="Try the search again in a moment."
          onRetry={() => void results.refetch()}
        />
      ) : null}
      {first?.mode === "KEYWORD_ONLY" ? (
        <Notice
          tone="warning"
          title={keywordOnly(first.degraded_reason).title}
          role="status"
        >
          <p>{keywordOnly(first.degraded_reason).detail}</p>
        </Notice>
      ) : null}
      {first ? (
        <div
          className={`discover-layout${selectedWork ? " discover-layout--detail" : ""}`}
        >
          <aside className="discover-filters" aria-label="Search filters">
            <Facets
              title="Research type"
              name="research_type"
              facets={first.research_type_facets}
              selected={researchTypes}
              onChange={(next) => applyFilters(next, departmentIds)}
            />
            <Facets
              title="Department"
              name="department_id"
              facets={first.department_facets}
              selected={departmentIds}
              onChange={(next) => applyFilters(researchTypes, next)}
            />
          </aside>
          <section
            className="discover-results"
            aria-labelledby="discover-results-title"
          >
            <div className="discover-results__head">
              <h2 id="discover-results-title">
                {first.total === 1 ? "1 result" : `${first.total} results`}
              </h2>
              <span className="muted">
                {first.mode === "HYBRID"
                  ? "Keyword and semantic relevance"
                  : "Keyword relevance"}
              </span>
            </div>
            {first.total === 0 ? (
              <EmptyState icon="search" title="No authorized research matches">
                <p>Try broader words or remove a filter.</p>
              </EmptyState>
            ) : (
              <ol
                className="discover-results__list"
                aria-label="Research search results"
              >
                {items.map((item) => (
                  <SearchResultCard
                    key={item.research_work_id}
                    result={item}
                    selected={item.research_work_id === selectedWorkId}
                    onExplore={() => {
                      const next = new URLSearchParams(params);
                      next.set("work", item.research_work_id);
                      next.delete("area");
                      setParams(next);
                    }}
                  />
                ))}
              </ol>
            )}
            {results.hasNextPage ? (
              <Button
                variant="secondary"
                disabled={results.isFetchingNextPage}
                onClick={() => void results.fetchNextPage()}
              >
                {results.isFetchingNextPage ? "Loading…" : "Show more results"}
              </Button>
            ) : null}
          </section>
          {selectedWork ? (
            <RelationshipPanel
              work={selectedWork}
              areaId={selectedAreaId}
              onArea={(value) => {
                const next = new URLSearchParams(params);
                next.set("area", value);
                setParams(next);
              }}
              onClose={() => {
                const next = new URLSearchParams(params);
                next.delete("work");
                next.delete("area");
                setParams(next);
              }}
            />
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
