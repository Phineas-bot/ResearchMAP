import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { type FormEvent, useId, useRef, useState } from "react";
import {
  Link,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { cx } from "../../ui/cx";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { EmptyState, Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { Rev } from "../../ui/When";
import type { Me } from "../identity/api";
import { RESEARCH_TYPE_LABELS, type ResearchType } from "../proposals/api";
import {
  collaborationKeys,
  type EligibleWork,
  getEligibleWorks,
  getRequest,
  type RequestKind,
  reviseRequest,
  sendRequest,
} from "./api";
import { RequestForm } from "./RequestForm";
import type { RequestFormValues } from "./schema";
import { KIND_TITLE, openQuestion } from "./wording";

type KindFilter = "all" | RequestKind;

const KIND_FILTERS: readonly { value: KindFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "CONTRIBUTION", label: "Contribute" },
  { value: "CONTINUATION", label: "Continue" },
];
const EMPTY_CONTENT = { summary: "", plan: "", asks_for: "" };

function researchType(value: string): string {
  return RESEARCH_TYPE_LABELS[value as ResearchType] ?? value;
}

function EligibleRow({
  work,
  selected,
  onChoose,
}: {
  work: EligibleWork;
  selected: boolean;
  onChoose: () => void;
}) {
  return (
    <li
      className={cx(
        "rows__row",
        "eligible-row",
        selected && "request-row--selected",
      )}
    >
      <div className="eligible-row__text">
        <strong>{work.title}</strong>
        <span className="muted">
          {researchType(work.research_type)} · {work.registered_year} · Led by{" "}
          {work.lead.display_name}
        </span>
      </div>
      <div className="eligible-row__kind">
        <Badge tone={work.kind === "CONTRIBUTION" ? "info" : "neutral"}>
          {work.kind === "CONTRIBUTION"
            ? "Active: contribute"
            : "Completed: continue"}
        </Badge>
      </div>
      <div className="eligible-row__action">
        <Button
          size="sm"
          variant={selected ? "primary" : "secondary"}
          aria-pressed={selected}
          aria-label={`${selected ? "Chosen" : "Choose"}: ${work.title}`}
          onClick={onChoose}
        >
          {selected ? "Chosen" : "Choose"}
        </Button>
      </div>
    </li>
  );
}

export function NewRequestPage({ me }: { me: Me }) {
  const searchId = useId();
  const formTitleId = useId();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const kindParam = params.get("kind");
  const kind: RequestKind | null =
    kindParam === "CONTRIBUTION" || kindParam === "CONTINUATION"
      ? kindParam
      : null;
  const query = params.get("q") ?? "";
  const [search, setSearch] = useState(query);
  const works = useInfiniteQuery({
    queryKey: collaborationKeys.eligible(kind, query),
    queryFn: ({ pageParam, signal }) =>
      getEligibleWorks(kind, query, pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
  const items = works.data?.pages.flatMap((page) => page.items) ?? [];
  const selectedId = params.get("work");
  const selected = items.find((work) => work.research_work_id === selectedId);
  // One key per work, so a retried send is recorded once.
  const attempt = useRef<{ work: string; key: string } | null>(null);
  const mutation = useMutation({
    mutationFn: ({
      work,
      values,
    }: {
      work: EligibleWork;
      values: RequestFormValues;
    }) => {
      const current =
        attempt.current?.work === work.research_work_id
          ? attempt.current
          : { work: work.research_work_id, key: crypto.randomUUID() };
      attempt.current = current;
      return sendRequest(
        me.csrf_token,
        work.research_work_id,
        {
          kind: work.kind,
          summary: values.summary,
          plan: values.plan,
          asks_for: values.asks_for,
          research_output_id: values.research_output_id || null,
        },
        current.key,
      );
    },
    onSuccess: (created) => {
      attempt.current = null;
      void queryClient.invalidateQueries({ queryKey: collaborationKeys.all });
      void navigate(`/collaboration?box=sent&request=${created.id}`);
    },
  });

  function update(next: Record<string, string | null>) {
    const merged = new URLSearchParams(params);
    for (const [key, value] of Object.entries(next)) {
      if (value) merged.set(key, value);
      else merged.delete(key);
    }
    setParams(merged);
  }

  const filtered = Boolean(kind || query);
  return (
    <div className="page">
      <PageHeader
        breadcrumb={[
          { label: "Collaboration", to: "/collaboration" },
          { label: "New request" },
        ]}
        title="New request"
        description="Offer to contribute to active research, or ask to continue completed research, in your department. The lead researcher decides."
      />

      <section className="section" aria-labelledby={`${searchId}-title`}>
        <h2 id={`${searchId}-title`} className="section__title">
          Choose the research
        </h2>
        <div className="list-toolbar">
          <SegmentedControl
            label="Request type"
            value={kind ?? "all"}
            onValueChange={(next) =>
              update({ kind: next === "all" ? null : next, work: null })
            }
            options={KIND_FILTERS}
          />
          <form
            className="search-input"
            role="search"
            onSubmit={(event: FormEvent<HTMLFormElement>) => {
              event.preventDefault();
              update({ q: search.trim() || null, work: null });
            }}
          >
            <label htmlFor={searchId} className="visually-hidden">
              Search by title
            </label>
            <Icon name="search" size={15} />
            <input
              id={searchId}
              className="input"
              type="search"
              placeholder="Search by title"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </form>
        </div>

        {works.isPending ? (
          <Skeleton label="Loading research you can ask about…" rows={3} />
        ) : null}
        {works.isError ? (
          <ProblemNotice
            error={works.error}
            fallback="The research list couldn't be loaded."
            onRetry={() => void works.refetch()}
          />
        ) : null}
        {works.isSuccess && items.length === 0 ? (
          <EmptyState
            icon="search"
            title={
              filtered
                ? "No research matches"
                : "There is no research you can ask about yet"
            }
            actions={
              filtered ? (
                <Button
                  onClick={() => {
                    setSearch("");
                    update({ kind: null, q: null, work: null });
                  }}
                >
                  Show all research
                </Button>
              ) : null
            }
          >
            <p>
              {filtered
                ? "Try another request type or a different part of the title."
                : "Research led by other people in your department appears here."}
            </p>
          </EmptyState>
        ) : null}
        {items.length > 0 ? (
          <div className="rows rows--eligible">
            <div className="rows__head" aria-hidden="true">
              <span>Research</span>
              <span>Request type</span>
              <span />
            </div>
            <ul className="rows__list" aria-label="Research you can ask about">
              {items.map((work) => (
                <EligibleRow
                  key={work.research_work_id}
                  work={work}
                  selected={work.research_work_id === selectedId}
                  onChoose={() => {
                    mutation.reset();
                    update({ work: work.research_work_id });
                  }}
                />
              ))}
            </ul>
          </div>
        ) : null}
        {works.hasNextPage ? (
          <div>
            <Button
              disabled={works.isFetchingNextPage}
              onClick={() => void works.fetchNextPage()}
            >
              {works.isFetchingNextPage ? "Loading…" : "Show more"}
            </Button>
          </div>
        ) : null}
        <p className="muted request-note">
          <Icon name="lock" size={14} />
          <span>
            You see only the title, type, year, lead researcher and recorded
            outputs of research you don&apos;t take part in.
          </span>
        </p>
      </section>

      {selected ? (
        <section className="panel" aria-labelledby={formTitleId}>
          <div className="panel__head">
            <h2 id={formTitleId} className="panel__title">
              {KIND_TITLE[selected.kind]}: {selected.title}
            </h2>
          </div>
          <div className="panel__body request-compose">
            <p className="request-panel__visibility">
              <Icon name="eye" size={14} />
              <span>
                Only you and {selected.lead.display_name} will see this request.
              </span>
            </p>
            <RequestForm
              key={selected.research_work_id}
              initial={EMPTY_CONTENT}
              outputs={selected.outputs}
              submitLabel="Send request"
              error={mutation.error}
              onSubmit={(values) =>
                mutation.mutateAsync({ work: selected, values })
              }
              cancelTo="/collaboration"
            />
          </div>
        </section>
      ) : null}
    </div>
  );
}

export function ReviseRequestPage({ me }: { me: Me }) {
  const { requestId = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const attempt = useRef<string | null>(null);
  const detail = useQuery({
    queryKey: collaborationKeys.request(requestId),
    queryFn: ({ signal }) => getRequest(requestId, signal),
  });
  const mutation = useMutation({
    mutationFn: (values: RequestFormValues) => {
      attempt.current ??= crypto.randomUUID();
      return reviseRequest(
        me.csrf_token,
        requestId,
        {
          summary: values.summary,
          plan: values.plan,
          asks_for: values.asks_for,
        },
        attempt.current,
      );
    },
    onSuccess: (updated) => {
      attempt.current = null;
      queryClient.setQueryData(collaborationKeys.request(updated.id), updated);
      void queryClient.invalidateQueries({ queryKey: collaborationKeys.all });
      void navigate(`/collaboration?box=sent&request=${updated.id}`);
    },
  });
  const breadcrumb = [
    { label: "Collaboration", to: "/collaboration" },
    { label: "Revise request" },
  ];

  if (detail.isPending) {
    return (
      <div className="page">
        <PageHeader breadcrumb={breadcrumb} title="Revise request" />
        <Skeleton label="Loading the request…" rows={3} />
      </div>
    );
  }
  if (detail.isError) {
    return (
      <div className="page">
        <PageHeader breadcrumb={breadcrumb} title="Revise request" />
        <ProblemNotice
          variant="page"
          error={detail.error}
          title="This request couldn't be loaded"
          fallback="Nothing was changed. Try again in a moment."
          onRetry={() => void detail.refetch()}
        />
      </div>
    );
  }
  const request = detail.data;
  const question = openQuestion(request);
  return (
    <div className="page">
      <PageHeader
        breadcrumb={breadcrumb}
        title={`Revise: ${request.work_title}`}
        description={
          <>
            Answer {request.recipient.display_name}&apos;s question with a
            revised request. <Rev n={request.revision.number} /> stays in the
            history.
          </>
        }
      />
      {!request.can_revise ? (
        <Notice
          tone="info"
          title="This request can't be revised now"
          actions={
            <Button asChild>
              <Link to={`/collaboration?request=${request.id}`}>
                Back to the request
              </Link>
            </Button>
          }
        >
          A request is revised only to answer a clarification question.
        </Notice>
      ) : (
        <div className="panel">
          <div className="panel__body request-compose">
            {question ? (
              <Notice
                tone="warning"
                title={`${request.recipient.display_name} asked`}
              >
                <blockquote className="request-quote">
                  {question.note}
                </blockquote>
              </Notice>
            ) : null}
            <RequestForm
              initial={{
                summary: request.revision.summary,
                plan: request.revision.plan,
                asks_for: request.revision.asks_for,
              }}
              outputs={null}
              submitLabel={
                <span>
                  Send <Rev n={request.revision.number + 1} />
                </span>
              }
              error={mutation.error}
              onSubmit={(values) => mutation.mutateAsync(values)}
              cancelTo={`/collaboration?request=${request.id}`}
            />
          </div>
        </div>
      )}
    </div>
  );
}
