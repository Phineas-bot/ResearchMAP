import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate } from "react-router-dom";
import { z } from "zod";

import { useInstitution } from "../../design/institution";
import { Badge } from "../../ui/Badge";
import { AppearanceSelect } from "../../ui/AppearanceSelect";
import { Brand } from "../../ui/Brand";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { summaryItems } from "../../ui/forms";
import { Icon } from "../../ui/Icon";
import { EmptyState, ProblemNotice, Skeleton } from "../../ui/States";
import { useSession } from "../identity/session";
import {
  getPublicAreas,
  getPublicOrganization,
  type PublicCount,
  type PublicResearch,
  type PublicSearch,
  publicKeys,
  publicSearchUrl,
  searchPublicResearch,
} from "./api";
import { outputType, publishedOn, researchType, VISIBILITY } from "./format";
import { PUBLIC_HOME } from "./PublicPortalPages";
import {
  DEFAULT_INTRODUCTION,
  type PublicSite,
  publicSiteFromEnv,
} from "./site";

/** Key figures appear only once there is enough published work to be meaningful. */
export const KEY_FIGURES_FROM = 10;
const RECENT: PublicSearch = {
  query: "",
  author: "",
  area: "",
  faculty: "",
  department: "",
  page: 1,
  pageSize: 6,
};
const TOP_AREAS = 12;
const WORKSPACE = "/workspace";

const schema = z.object({
  query: z.string().trim().max(200, "Use 200 characters or fewer."),
});
type Values = z.infer<typeof schema>;

function works(count: number): string {
  return count === 1 ? "1 work" : `${count} works`;
}

/** A plain number, read aloud as "74 published works". */
function Count({ value }: { value: number }) {
  return (
    <span className="home-count">
      {value}{" "}
      <span className="visually-hidden">
        published {value === 1 ? "work" : "works"}
      </span>
    </span>
  );
}

function CountRow({ to, name, count }: PublicCount & { to: string }) {
  return (
    <Link className="count-row" to={to}>
      <span className="count-row__name">{name}</span> <Count value={count} />
    </Link>
  );
}

/** Sign in, or the way back to the workspace; nothing while the session is unknown. */
function EntryAction({ size }: { size?: "lg" }) {
  const session = useSession();
  if (session.isPending) return null;
  // The session couldn't be checked: the workspace checks it again and offers a retry,
  // and sends a signed-out visitor to sign in.
  if (session.isError) {
    return (
      <Button asChild variant="primary" size={size}>
        <Link to={WORKSPACE}>Open the workspace</Link>
      </Button>
    );
  }
  return session.data ? (
    <Button asChild variant="primary" size={size}>
      <Link to={WORKSPACE}>Go to your workspace</Link>
    </Button>
  ) : (
    <Button asChild variant="primary" size={size}>
      <Link to="/sign-in">Sign in</Link>
    </Button>
  );
}

function InsideText() {
  const session = useSession();
  if (session.isError) {
    return (
      <p>
        We couldn't check whether you're signed in. Open the workspace to sign
        in or carry on where you left off.
      </p>
    );
  }
  return session.data ? (
    <p>
      You're signed in. Your proposals, research works and reviews are in your
      workspace.
    </p>
  ) : (
    <p>
      Sign in with your university account to propose research, submit your work
      and follow it through review.
    </p>
  );
}

function HomeHeader() {
  return (
    <header className="home-header">
      <div className="home-wrap home-header__row">
        <Brand home="/" />
        <nav className="home-header__nav" aria-label="Site">
          <Link className="home-header__browse" to={PUBLIC_HOME}>
            Browse research
          </Link>
          <EntryAction />
          <AppearanceSelect />
        </nav>
      </div>
    </header>
  );
}

function Hero({ site }: { site: PublicSite }) {
  const institution = useInstitution();
  const navigate = useNavigate();
  const [focusKey, setFocusKey] = useState(0);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { query: "" },
    shouldFocusError: false,
  });
  const fields = [
    { name: "query" as const, id: "home-search", label: "Search" },
  ];
  const error = form.formState.errors.query?.message;
  return (
    <section className="home-hero" aria-labelledby="home-title">
      <div className="home-wrap home-hero__body">
        <h1 id="home-title">
          {institution.name
            ? `Research published at ${institution.name}`
            : "Published research"}
        </h1>
        <p className="home-hero__intro">
          {site.introduction ?? DEFAULT_INTRODUCTION}
        </p>
        <form
          className="home-search"
          role="search"
          noValidate
          onSubmit={form.handleSubmit(
            (values) => navigate(publicSearchUrl({ q: values.query })),
            () => setFocusKey((count) => count + 1),
          )}
        >
          <ErrorSummary
            action="searching"
            items={summaryItems(form.formState.errors, fields)}
            focusKey={focusKey}
          />
          <label htmlFor="home-search">Search published research</label>
          <div className="home-search__row">
            <div className="home-search__box">
              <Icon name="search" size={18} />
              <input
                id="home-search"
                className="input"
                type="search"
                autoComplete="off"
                placeholder="Title, author, research area or department"
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? "home-search-error" : undefined}
                {...form.register("query")}
              />
            </div>
            <Button type="submit" variant="primary" size="lg">
              Search
            </Button>
          </div>
          {error ? (
            <p id="home-search-error" className="field__error">
              {error}
            </p>
          ) : null}
        </form>
      </div>
    </section>
  );
}

function KeyFigures({
  works: total,
  areas,
  faculties,
}: {
  works: number;
  areas: number;
  faculties: number;
}) {
  return (
    <section className="home-figures" aria-label="Key figures">
      <dl className="home-wrap home-figures__list">
        <div className="home-figure">
          <dt>published works</dt>
          <dd>{total}</dd>
        </div>
        <div className="home-figure">
          <dt>research areas</dt>
          <dd>{areas}</dd>
        </div>
        <div className="home-figure">
          <dt>faculties represented</dt>
          <dd>{faculties}</dd>
        </div>
      </dl>
    </section>
  );
}

function RecentCard({ item }: { item: PublicResearch }) {
  const facts = [
    researchType(item.research_type),
    outputType(item.output_type),
    item.department,
  ].filter((value): value is string => Boolean(value));
  return (
    <li className="panel home-card">
      <div className="home-card__head">
        <h3>
          <Link to={PUBLIC_HOME + "/" + item.identifier}>
            {item.title ?? "Untitled research"}
          </Link>
        </h3>
        {item.full_text.available ? (
          <Badge tone="success">Full text</Badge>
        ) : null}
      </div>
      {item.authors.length ? (
        <p className="home-card__authors">{item.authors.join(", ")}</p>
      ) : null}
      {facts.length ? <p className="muted">{facts.join(" · ")}</p> : null}
      {item.public_summary ? (
        <p className="home-card__summary">{item.public_summary}</p>
      ) : null}
      <p className="home-card__meta muted">
        <span>Published {publishedOn(item.published_on)}</span>
        <span className="mono">{item.identifier}</span>
      </p>
    </li>
  );
}

function SectionHead({
  id,
  title,
  aside,
}: {
  id: string;
  title: string;
  aside?: ReactNode;
}) {
  return (
    <div className="home-section__head">
      <h2 id={id}>{title}</h2>
      {aside}
    </div>
  );
}

function Explore() {
  const areas = useQuery({
    queryKey: publicKeys.areas,
    queryFn: ({ signal }) => getPublicAreas(signal),
  });
  const organization = useQuery({
    queryKey: publicKeys.faculties,
    queryFn: ({ signal }) => getPublicOrganization(signal),
  });
  const lead = <span className="muted">Number of published works</span>;
  const top = [...(areas.data?.items ?? [])]
    .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name))
    .slice(0, TOP_AREAS);
  const allAreas = areas.data?.items.length ?? 0;
  const faculties = organization.data?.faculties ?? [];
  const others = organization.data?.other_departments ?? [];

  return (
    <>
      {areas.isPending ? (
        <Skeleton label="Loading research areas…" rows={3} />
      ) : areas.isError ? (
        <ProblemNotice
          error={areas.error}
          title="Research areas couldn't be loaded"
          fallback="Try again in a moment."
          onRetry={() => void areas.refetch()}
        />
      ) : top.length ? (
        <section className="home-section" aria-labelledby="home-areas">
          <SectionHead
            id="home-areas"
            title="Explore by research area"
            aside={lead}
          />
          <div className="panel home-explore">
            <ul className="home-area-grid">
              {top.map((area) => (
                <li key={area.name}>
                  <CountRow
                    to={publicSearchUrl({ area: area.name })}
                    {...area}
                  />
                </li>
              ))}
            </ul>
            {allAreas > top.length ? (
              <p className="home-explore__foot muted">
                <span>
                  The {top.length} areas with the most published works
                </span>
                <Link to={PUBLIC_HOME}>All {allAreas} research areas</Link>
              </p>
            ) : null}
          </div>
        </section>
      ) : null}

      {organization.isPending ? (
        <Skeleton label="Loading faculties…" rows={3} />
      ) : organization.isError ? (
        <ProblemNotice
          error={organization.error}
          title="Faculties couldn't be loaded"
          fallback="Try again in a moment."
          onRetry={() => void organization.refetch()}
        />
      ) : faculties.length || others.length ? (
        <section className="home-section" aria-labelledby="home-faculties">
          <SectionHead
            id="home-faculties"
            title="Explore by faculty and department"
            aside={lead}
          />
          <ul className="home-faculty-grid">
            {faculties.map((faculty) => (
              <li key={faculty.name} className="panel home-faculty">
                <div className="home-faculty__head">
                  <h3>
                    <Link to={publicSearchUrl({ faculty: faculty.name })}>
                      {faculty.name}
                    </Link>
                  </h3>
                  <span className="muted">
                    {works(faculty.count)} published
                  </span>
                </div>
                <ul aria-label={`Departments of ${faculty.name}`}>
                  {faculty.departments.map((department) => (
                    <li key={department.name}>
                      <CountRow
                        to={publicSearchUrl({
                          faculty: faculty.name,
                          department: department.name,
                        })}
                        {...department}
                      />
                    </li>
                  ))}
                </ul>
              </li>
            ))}
            {others.length ? (
              <li className="panel home-faculty">
                <div className="home-faculty__head">
                  <h3>Other departments</h3>
                  <span className="muted">Published without a faculty</span>
                </div>
                <ul aria-label="Other departments">
                  {others.map((department) => (
                    <li key={department.name}>
                      <CountRow
                        to={publicSearchUrl({
                          department: department.name,
                          without_faculty: "true",
                        })}
                        {...department}
                      />
                    </li>
                  ))}
                </ul>
              </li>
            ) : null}
          </ul>
        </section>
      ) : null}
    </>
  );
}

function HomeFooter({ site }: { site: PublicSite }) {
  const institution = useInstitution();
  return (
    <footer className="home-footer">
      <div className="home-wrap home-footer__row">
        <div className="home-footer__institution">
          <strong>{institution.name ?? "ResearchMAP"}</strong>
          {site.contactEmail ? (
            <span>
              Contact:{" "}
              <a href={`mailto:${site.contactEmail}`}>{site.contactEmail}</a>
            </span>
          ) : null}
        </div>
        {site.privacyUrl || site.accessibilityUrl ? (
          <nav className="home-footer__links" aria-label="Footer">
            {site.privacyUrl ? (
              <a href={site.privacyUrl}>Privacy notice</a>
            ) : null}
            {site.accessibilityUrl ? (
              <a href={site.accessibilityUrl}>Accessibility statement</a>
            ) : null}
          </nav>
        ) : null}
      </div>
    </footer>
  );
}

/**
 * The public homepage at `/` for everyone, signed in or not (RM-097). Every number and
 * record comes from approved publication records through the public API.
 */
export function HomePage() {
  const site = publicSiteFromEnv(import.meta.env);
  const recent = useQuery({
    queryKey: publicKeys.search(RECENT),
    queryFn: ({ signal }) => searchPublicResearch(RECENT, signal),
  });
  const areas = useQuery({
    queryKey: publicKeys.areas,
    queryFn: ({ signal }) => getPublicAreas(signal),
  });
  const organization = useQuery({
    queryKey: publicKeys.faculties,
    queryFn: ({ signal }) => getPublicOrganization(signal),
  });
  const total = recent.data?.total ?? 0;

  return (
    <div className="home">
      <a className="skip-link" href="#content">
        Skip to main content
      </a>
      <HomeHeader />
      <main id="content" className="home__main" tabIndex={-1}>
        <Hero site={site} />
        {total >= KEY_FIGURES_FROM && areas.data && organization.data ? (
          <KeyFigures
            works={total}
            areas={areas.data.items.length}
            faculties={organization.data.faculties.length}
          />
        ) : null}
        <div className="home-wrap home__sections">
          <section className="home-section" aria-labelledby="home-recent">
            <SectionHead
              id="home-recent"
              title="Recently published"
              aside={
                total > 0 ? (
                  <Link to={PUBLIC_HOME}>Browse all published research</Link>
                ) : null
              }
            />
            {recent.isPending ? (
              <Skeleton label="Loading recently published research…" rows={3} />
            ) : recent.isError ? (
              <ProblemNotice
                error={recent.error}
                title="Published research couldn't be loaded"
                fallback="Try again in a moment."
                onRetry={() => void recent.refetch()}
              />
            ) : total === 0 ? (
              <EmptyState icon="doc" title="No research has been published yet">
                <p>Approved research appears here once it is released.</p>
              </EmptyState>
            ) : (
              <ul
                className="home-cards"
                aria-label="Recently published research"
              >
                {recent.data.items.map((item) => (
                  <RecentCard key={item.identifier} item={item} />
                ))}
              </ul>
            )}
          </section>

          {total > 0 ? <Explore /> : null}

          <section className="home-section" aria-labelledby="home-inside">
            <div className="panel home-inside">
              <div className="home-inside__text">
                <h2 id="home-inside">For students and staff</h2>
                <InsideText />
              </div>
              <EntryAction size="lg" />
            </div>
          </section>

          <p className="home-visibility muted">
            <Icon name="eye" size={14} />
            {VISIBILITY}
          </p>
        </div>
      </main>
      <HomeFooter site={site} />
    </div>
  );
}
