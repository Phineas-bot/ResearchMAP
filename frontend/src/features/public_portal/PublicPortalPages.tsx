import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect } from "react";
import { useForm } from "react-hook-form";
import { Link, Outlet, useParams, useSearchParams } from "react-router-dom";
import { z } from "zod";

import { isApiProblemError } from "../../api/client";
import { Badge } from "../../ui/Badge";
import { AppearanceMenu } from "../../ui/AppearanceMenu";
import { Brand } from "../../ui/Brand";
import { Button } from "../../ui/Button";
import { Field, SelectInput } from "../../ui/Field";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { EmptyState, ProblemNotice, Skeleton } from "../../ui/States";
import {
  fullTextUrl,
  getPublicAreas,
  getPublicResearch,
  type PublicResearch,
  publicKeys,
  searchPublicResearch,
} from "./api";
import {
  outputType,
  publishedOn,
  releaseTime,
  researchType,
  VISIBILITY,
} from "./format";
import { PublicFooter } from "./PublicFooter";
import { publicSiteFromEnv } from "./site";

export const PUBLIC_HOME = "/public/research";
/** A light frame for anonymous visitors: no session is read or required. */
export function PublicLayout() {
  return (
    <div className="public">
      <a className="skip-link" href="#content">
        Skip to main content
      </a>
      <header className="public__header">
        <Brand home={PUBLIC_HOME} />
        <nav aria-label="Public research">
          <Link to={PUBLIC_HOME}>Browse research</Link>
          <Link to="/sign-in">Staff and student sign in</Link>
          <AppearanceMenu />
        </nav>
      </header>
      <main id="content" className="public__main" tabIndex={-1}>
        <Outlet />
      </main>
      <PublicFooter site={publicSiteFromEnv(import.meta.env)} />
    </div>
  );
}

const schema = z.object({
  query: z.string().trim().max(200, "Use 200 characters or fewer."),
  area: z.string(),
});
type Values = z.infer<typeof schema>;

function Visibility() {
  return (
    <p className="meta-item muted public-visibility">
      <Icon name="eye" size={14} />
      {VISIBILITY}
    </p>
  );
}

function ResultCard({ item }: { item: PublicResearch }) {
  const facts = [
    researchType(item.research_type),
    outputType(item.output_type),
    item.department,
  ].filter((value): value is string => Boolean(value));
  return (
    <li className="panel public-result">
      <div className="public-result__head">
        <h3>
          <Link to={PUBLIC_HOME + "/" + item.identifier}>
            {item.title ?? "Untitled research"}
          </Link>
        </h3>
        {item.full_text.available ? (
          <Badge tone="success">Full text</Badge>
        ) : null}
      </div>
      {item.authors.length ? <p>{item.authors.join(", ")}</p> : null}
      {facts.length ? <p className="muted">{facts.join(" · ")}</p> : null}
      {item.public_summary ? (
        <p className="public-result__summary">{item.public_summary}</p>
      ) : null}
      <div className="public-result__meta">
        <span className="muted">
          Published {publishedOn(item.published_on)}
        </span>
        {item.research_areas.map((area) => (
          <Badge key={area} tone="neutral">
            {area}
          </Badge>
        ))}
      </div>
    </li>
  );
}

export function PublicSearchPage() {
  const [params, setParams] = useSearchParams();
  const query = params.get("q") ?? "";
  const area = params.get("area") ?? "";
  const author = params.get("author") ?? "";
  const faculty = params.get("faculty") ?? "";
  const department = params.get("department") ?? "";
  const withoutFaculty = params.get("without_faculty") === "true";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const search = {
    query,
    area,
    author,
    faculty,
    department,
    withoutFaculty,
    page,
  };
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { query, area },
    shouldFocusError: false,
  });
  useEffect(() => form.reset({ query, area }), [form, query, area]);
  const results = useQuery({
    queryKey: publicKeys.search(search),
    queryFn: ({ signal }) => searchPublicResearch(search, signal),
    placeholderData: keepPreviousData,
  });
  const areas = useQuery({
    queryKey: publicKeys.areas,
    queryFn: ({ signal }) => getPublicAreas(signal),
  });
  const data = results.data;
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  function go(next: Partial<typeof search>) {
    const merged = { ...search, page: 1, ...next };
    const values = new URLSearchParams();
    if (merged.query) values.set("q", merged.query);
    if (merged.area) values.set("area", merged.area);
    if (merged.author) values.set("author", merged.author);
    if (merged.faculty) values.set("faculty", merged.faculty);
    if (merged.department) values.set("department", merged.department);
    if (merged.withoutFaculty) values.set("without_faculty", "true");
    if (merged.page > 1) values.set("page", String(merged.page));
    setParams(values);
  }

  return (
    <div className="page public-page">
      <PageHeader
        title="Published research"
        description="Search research the institution has approved for public release"
      />
      <form
        className="public-search"
        noValidate
        role="search"
        onSubmit={form.handleSubmit((values) =>
          go({ query: values.query.trim(), area: values.area }),
        )}
      >
        <Field
          id="public-query"
          label="Search"
          hint="Title, summary, author, research area or department"
          error={form.formState.errors.query?.message}
        >
          <input className="input" type="search" {...form.register("query")} />
        </Field>
        <Field id="public-area" label="Research area">
          <SelectInput {...form.register("area")}>
            <option value="">All research areas</option>
            {(areas.data?.items ?? []).map((item) => (
              <option key={item.name} value={item.name}>
                {item.name} ({item.count})
              </option>
            ))}
          </SelectInput>
        </Field>
        <Button type="submit" variant="primary">
          Search
        </Button>
      </form>
      <Visibility />
      {author ? (
        <p className="public-filter">
          Showing research by <strong>{author}</strong>.{" "}
          <Button variant="ghost" size="sm" onClick={() => go({ author: "" })}>
            Show all authors
          </Button>
        </p>
      ) : null}
      {faculty || department || withoutFaculty ? (
        <p className="public-filter">
          Showing research from{" "}
          <strong>{[department, faculty].filter(Boolean).join(", ")}</strong>
          {withoutFaculty ? " published without a faculty" : ""}.{" "}
          <Button
            variant="ghost"
            size="sm"
            onClick={() =>
              go({ faculty: "", department: "", withoutFaculty: false })
            }
          >
            Show all faculties
          </Button>
        </p>
      ) : null}

      {results.isPending ? (
        <Skeleton label="Loading published research…" rows={4} />
      ) : null}
      {results.isError ? (
        <ProblemNotice
          variant="page"
          error={results.error}
          title="Published research couldn't be loaded"
          fallback="Try again in a moment."
          onRetry={() => void results.refetch()}
        />
      ) : null}
      {data && data.total === 0 ? (
        query || area || author || faculty || department || withoutFaculty ? (
          <EmptyState icon="search" title="No published research matches">
            <p>Try other words or choose all research areas.</p>
          </EmptyState>
        ) : (
          <EmptyState icon="doc" title="No research has been published yet">
            <p>Approved research appears here once it is released.</p>
          </EmptyState>
        )
      ) : null}
      {data && data.total > 0 ? (
        <section
          className="public-results"
          aria-labelledby="public-results-title"
        >
          <h2 id="public-results-title">
            {data.total === 1 ? "1 result" : `${data.total} results`}
          </h2>
          <ol className="public-results__list" aria-label="Published research">
            {data.items.map((item) => (
              <ResultCard key={item.identifier} item={item} />
            ))}
          </ol>
          {pages > 1 ? (
            <nav className="public-pages" aria-label="Result pages">
              <Button
                variant="secondary"
                disabled={page <= 1}
                onClick={() => go({ page: page - 1 })}
              >
                Previous
              </Button>
              <span className="muted">
                Page {page} of {pages}
              </span>
              <Button
                variant="secondary"
                disabled={page >= pages}
                onClick={() => go({ page: page + 1 })}
              >
                Next
              </Button>
            </nav>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </>
  );
}

const BACK = [{ label: "Published research", to: PUBLIC_HOME }];

export function PublicRecordPage() {
  const { identifier = "" } = useParams();
  const record = useQuery({
    queryKey: publicKeys.record(identifier),
    queryFn: ({ signal }) => getPublicResearch(identifier, signal),
    // "Not available" is a final answer; retrying it only delays the page.
    retry: (count, error) =>
      !(isApiProblemError(error) && error.code === "not_found") && count < 3,
  });

  if (record.isPending) {
    return (
      <div className="page public-page">
        <PageHeader breadcrumb={BACK} title="Loading research…" />
        <Skeleton label="Loading published research…" rows={4} variant="text" />
      </div>
    );
  }
  if (record.isError) {
    const missing =
      isApiProblemError(record.error) && record.error.code === "not_found";
    return (
      <div className="page public-page">
        <PageHeader breadcrumb={BACK} title="Research unavailable" />
        {missing ? (
          // The same answer for unknown, unapproved, embargoed and withdrawn records.
          <EmptyState icon="doc" title="This research isn't publicly available">
            <p>
              It may not exist, or it is not released for public access.{" "}
              <Link to={PUBLIC_HOME}>Browse published research</Link>.
            </p>
          </EmptyState>
        ) : (
          <ProblemNotice
            variant="page"
            error={record.error}
            title="This research couldn't be loaded"
            fallback="Try again in a moment."
            onRetry={() => void record.refetch()}
          />
        )}
      </div>
    );
  }
  const item = record.data;
  const fullText = item.full_text;
  return (
    <div className="page public-page">
      <PageHeader
        breadcrumb={BACK}
        title={item.title ?? "Untitled research"}
        meta={
          <span className="meta-item">
            Published {publishedOn(item.published_on)}
          </span>
        }
      />
      <div className="public-record">
        <div className="public-record__main">
          {item.public_summary ? (
            <section className="panel" aria-labelledby="public-summary-title">
              <div className="panel__head">
                <h2 id="public-summary-title" className="panel__title">
                  Summary
                </h2>
              </div>
              <p className="panel__body public-record__summary">
                {item.public_summary}
              </p>
            </section>
          ) : null}
          <section className="panel" aria-labelledby="public-file-title">
            <div className="panel__head">
              <h2 id="public-file-title" className="panel__title">
                Full text
              </h2>
            </div>
            <div className="panel__body">
              {fullText.available ? (
                <Button asChild variant="primary">
                  <a href={fullTextUrl(item.identifier)} download>
                    Download full text
                    {fullText.media_type === "application/pdf" ? " (PDF)" : ""}
                  </a>
                </Button>
              ) : fullText.available_from ? (
                <p>
                  The full text is embargoed until{" "}
                  <time dateTime={fullText.available_from}>
                    {releaseTime(fullText.available_from)}
                  </time>
                  .
                </p>
              ) : (
                <p className="muted">
                  The full text is not published. Only the details on this page
                  were approved for public release.
                </p>
              )}
            </div>
          </section>
        </div>
        <section className="panel" aria-labelledby="public-details-title">
          <div className="panel__head">
            <h2 id="public-details-title" className="panel__title">
              Details
            </h2>
          </div>
          <dl className="panel__body facts">
            <Fact label="Identifier">
              <span className="mono">{item.identifier}</span>
            </Fact>
            {item.authors.length ? (
              <Fact label={item.authors.length === 1 ? "Author" : "Authors"}>
                <ul className="public-links">
                  {item.authors.map((name) => (
                    <li key={name}>
                      <Link
                        to={PUBLIC_HOME + "?author=" + encodeURIComponent(name)}
                      >
                        {name}
                      </Link>
                    </li>
                  ))}
                </ul>
              </Fact>
            ) : null}
            {item.research_areas.length ? (
              <Fact label="Research areas">
                <ul className="public-links">
                  {item.research_areas.map((name) => (
                    <li key={name}>
                      <Link
                        to={PUBLIC_HOME + "?area=" + encodeURIComponent(name)}
                      >
                        {name}
                      </Link>
                    </li>
                  ))}
                </ul>
              </Fact>
            ) : null}
            {item.research_type ? (
              <Fact label="Research type">
                {researchType(item.research_type)}
              </Fact>
            ) : null}
            {item.output_type ? (
              <Fact label="Output type">{outputType(item.output_type)}</Fact>
            ) : null}
            {item.faculty ? <Fact label="Faculty">{item.faculty}</Fact> : null}
            {item.department ? (
              <Fact label="Department">{item.department}</Fact>
            ) : null}
          </dl>
        </section>
      </div>
      <Visibility />
    </div>
  );
}
