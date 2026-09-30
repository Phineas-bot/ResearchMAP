import { zodResolver } from "@hookform/resolvers/zod";
import { useInfiniteQuery } from "@tanstack/react-query";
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
import { RESEARCH_TYPE_LABELS } from "../proposals/api";
import {
  type SearchFacet,
  type SearchRequest,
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

function SearchResultCard({ result }: { result: SearchPageResult }) {
  return (
    <li className="panel discover-result">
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
    </li>
  );
}

type SearchPageResult = Awaited<
  ReturnType<typeof searchResearch>
>["items"][number];

export function DiscoverPage() {
  const [params, setParams] = useSearchParams();
  const query = params.get("q") ?? "";
  const researchTypes = params.getAll("research_type");
  const departmentIds = params.getAll("department_id");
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
      {first?.index_state !== "READY" && first ? (
        <Notice
          tone="warning"
          title="Semantic search is temporarily limited"
          role="status"
        >
          <p>
            Results use the authorized keyword index while the semantic index is{" "}
            {first.index_state.toLowerCase()}.
          </p>
        </Notice>
      ) : null}
      {first ? (
        <div className="discover-layout">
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
                  <SearchResultCard key={item.research_work_id} result={item} />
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
        </div>
      ) : null}
    </div>
  );
}
