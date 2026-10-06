import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment } from "react";
import { Link, useParams } from "react-router-dom";

import { isApiProblemError, requestJson } from "../../api/client";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { PageHeader } from "../../ui/PageHeader";
import { EmptyState, Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { When } from "../../ui/When";
import type { Me } from "../identity/api";
import {
  type AgentAction,
  type AgentActionStatus,
  agentKeys,
  agentName,
  confirmAction,
  declineAction,
  getAction,
  isAgentAccessOff,
} from "./api";

type Tone = "info" | "neutral" | "success" | "warning" | "danger";

const STATUS: Record<AgentActionStatus, { label: string; tone: Tone }> = {
  pending: { label: "Waiting for you", tone: "info" },
  running: { label: "Running", tone: "info" },
  completed: { label: "Done", tone: "success" },
  failed: { label: "Didn't go through", tone: "danger" },
  declined: { label: "Declined", tone: "neutral" },
  expired: { label: "Expired", tone: "neutral" },
  cancelled: { label: "Cancelled", tone: "neutral" },
  interrupted: { label: "Interrupted", tone: "warning" },
};
// Confirmed, but the server stopped mid-run: it waits to be confirmed again.
const STALLED = { label: "Interrupted", tone: "warning" as const };

const OUTCOME: Partial<Record<AgentActionStatus, string>> = {
  declined: "You declined it. Nothing was changed.",
  expired:
    "Nobody confirmed it within a day, so it expired. Nothing was changed.",
  cancelled:
    "It was cancelled: the agent took it back, or its connection ended. Nothing was changed.",
  interrupted:
    "ResearchMAP stopped while running it, and its agent connection has since ended, so it can't be finished. It may or may not have taken effect: check the record it concerns.",
};

function isRunning(error: unknown): boolean {
  return isApiProblemError(error) && error.code === "agent_action_running";
}

/** Pages in ResearchMAP where the person can look at what a decision is about. */
const TARGETS: readonly {
  pattern: RegExp;
  page: (id: string) => string;
  label: string;
}[] = [
  {
    pattern: /^\/api\/v1\/research-works\/([\w-]+)/,
    page: (id) => `/research-works/${id}`,
    label: "Open the research work",
  },
  {
    pattern: /^\/api\/v1\/publication-requests\/([\w-]+)/,
    page: (id) => `/publication-requests/${id}`,
    label: "Open the publication request",
  },
  {
    pattern: /^\/api\/v1\/submission-reviews\/([\w-]+)/,
    page: (id) => `/research-reviews/${id}`,
    label: "Open the review",
  },
  {
    pattern: /^\/api\/v1\/import-batches\/([\w-]+)/,
    page: (id) => `/imports/${id}`,
    label: "Open the import batch",
  },
  {
    pattern: /^\/api\/v1\/admin\/users(\/|$)/,
    page: () => "/admin/users",
    label: "Open user administration",
  },
];
const PROPOSAL_VERSION = /^\/api\/v1\/proposal-versions\/([\w-]+)\/reviews$/;

function humanize(key: string): string {
  const words = key.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function shown(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean")
    return String(value);
  return JSON.stringify(value);
}

/** The prepared request's values, one per line, secrets already hidden by the API. */
function Values({ values }: { values: unknown }) {
  if (values === null || values === undefined) {
    return <p className="muted">It sends no values.</p>;
  }
  if (typeof values !== "object" || Array.isArray(values)) {
    return <p>{shown(values)}</p>;
  }
  const entries = Object.entries(values as Record<string, unknown>);
  if (entries.length === 0) return <p className="muted">It sends no values.</p>;
  return (
    <dl className="facts">
      {entries.map(([key, value]) => (
        <Fragment key={key}>
          <dt>{humanize(key)}</dt>
          <dd>{shown(value)}</dd>
        </Fragment>
      ))}
    </dl>
  );
}

function ProposalTarget({ versionId }: { versionId: string }) {
  const revision = useQuery({
    queryKey: ["agents", "proposal-version", versionId],
    queryFn: ({ signal }) =>
      requestJson<{ proposal_id: string; title: string }>(
        `/api/v1/proposal-versions/${versionId}`,
        { signal },
      ),
  });
  if (!revision.data) return <span className="muted">A proposal revision</span>;
  return (
    <Link to={`/review-queue/${revision.data.proposal_id}`}>
      {revision.data.title}
    </Link>
  );
}

function Target({ path }: { path: string }) {
  const proposal = PROPOSAL_VERSION.exec(path);
  if (proposal) return <ProposalTarget versionId={proposal[1]} />;
  for (const { pattern, page, label } of TARGETS) {
    const match = pattern.exec(path);
    if (match) return <Link to={page(match[1])}>{label}</Link>;
  }
  return <span className="muted">Described in the title above</span>;
}

/** RM-098: one decision an agent prepared, which runs only when the user confirms it. */
export function AgentActionPage({ me }: { me: Me }) {
  const { actionId = "" } = useParams();
  const queryClient = useQueryClient();
  const action = useQuery({
    queryKey: agentKeys.action(actionId),
    queryFn: ({ signal }) => getAction(actionId, signal),
  });
  const settle = (updated: AgentAction) => {
    queryClient.setQueryData(agentKeys.action(actionId), updated);
    void queryClient.invalidateQueries({ queryKey: agentKeys.pending });
  };
  const confirm = useMutation({
    mutationFn: () => confirmAction(actionId, me.csrf_token),
    onSuccess: settle,
    // Already running, for example after a first click that timed out: show its state.
    onError: (error) => {
      if (isRunning(error)) void action.refetch();
    },
  });
  const decline = useMutation({
    mutationFn: () => declineAction(actionId, me.csrf_token),
    onSuccess: settle,
  });
  const breadcrumb = [
    { label: "Connected agents", to: "/connected-agents" },
    { label: "Agent request" },
  ];

  if (action.isPending) {
    return (
      <div className="page">
        <PageHeader title="Agent request" breadcrumb={breadcrumb} />
        <Skeleton label="Loading the agent's request…" rows={4} />
      </div>
    );
  }
  if (action.isError) {
    return (
      <div className="page">
        <PageHeader title="Agent request" breadcrumb={breadcrumb} />
        {isAgentAccessOff(action.error) ? (
          <EmptyState icon="info" title="Agent access is turned off">
            <p>This ResearchMAP doesn't accept AI agents.</p>
          </EmptyState>
        ) : (
          <ProblemNotice
            error={action.error}
            fallback="The agent's request couldn't be loaded."
            title="This request isn't available"
            onRetry={() => void action.refetch()}
            variant="page"
          />
        )}
      </div>
    );
  }

  const item = action.data;
  const status = item.stalled ? STALLED : STATUS[item.status];
  const busy = confirm.isPending || decline.isPending;
  const answerError = isRunning(confirm.error)
    ? null
    : (confirm.error ?? decline.error);
  const problem = (item.result as { error?: { message?: string } } | null)
    ?.error?.message;

  return (
    <div className="page agent-action-page">
      <PageHeader
        title={item.description || "Agent request"}
        breadcrumb={breadcrumb}
        meta={<Badge tone={status.tone}>{status.label}</Badge>}
      />
      <section className="panel" aria-labelledby="agent-action-what">
        <div className="panel__head">
          <h2 id="agent-action-what" className="panel__title">
            {item.can_confirm ? "What will happen" : "What was asked"}
          </h2>
        </div>
        <div className="panel__body agent-action__body">
          <dl className="facts">
            <dt>Prepared by</dt>
            <dd>{agentName(item.client_name)}</dd>
            <dt>Runs as</dt>
            <dd>
              You, {me.user.display_name}, as {item.role_name}
            </dd>
            <dt>About</dt>
            <dd>
              <Target path={item.path} />
            </dd>
            <dt>Request</dt>
            <dd className="mono">
              {item.method} {item.path}
              {item.query.length > 0
                ? `?${new URLSearchParams(item.query).toString()}`
                : ""}
            </dd>
            <dt>Prepared</dt>
            <dd>
              <When value={item.created_at} />
            </dd>
            {item.status === "pending" ? (
              <>
                <dt>Expires</dt>
                <dd>
                  <When value={item.expires_at} />
                </dd>
              </>
            ) : item.decided_at ? (
              <>
                <dt>{item.status === "running" ? "Confirmed" : "Decided"}</dt>
                <dd>
                  <When value={item.decided_at} />
                </dd>
              </>
            ) : null}
          </dl>
          <h3 className="agent-action__subtitle">Values</h3>
          <Values values={item.values} />
        </div>
      </section>
      {item.can_confirm ? (
        <>
          {item.stalled ? (
            <Notice tone="warning" title="It was interrupted">
              <p>
                ResearchMAP stopped while running it, so it may already have
                taken effect. Confirm again to finish it: ResearchMAP sends
                exactly the same request, and never applies the same request
                twice.
              </p>
            </Notice>
          ) : (
            <Notice tone="warning" title="Check it before you confirm">
              <p>
                It runs at once, as you, exactly as shown. Your agent can't
                confirm it for you, and nothing happens until you do.
              </p>
            </Notice>
          )}
          <ProblemNotice
            error={answerError}
            fallback="Your answer couldn't be saved. Try again."
          />
          <div className="form-actions">
            <Button
              variant="primary"
              disabled={busy}
              onClick={() => confirm.mutate()}
            >
              {confirm.isPending
                ? "Confirming…"
                : item.stalled
                  ? "Confirm again"
                  : "Confirm"}
            </Button>
            {item.can_decline ? (
              <Button disabled={busy} onClick={() => decline.mutate()}>
                Decline
              </Button>
            ) : null}
          </div>
        </>
      ) : item.status === "running" ? (
        <Notice
          tone="info"
          title="Running"
          role="status"
          actions={
            <Button onClick={() => void action.refetch()}>Check again</Button>
          }
        >
          <p>
            You confirmed it, and it is running now. This page shows the result
            when it is done.
          </p>
        </Notice>
      ) : item.status === "completed" ? (
        <Notice tone="success" title="Done" role="status">
          <p>ResearchMAP carried it out, as you.</p>
        </Notice>
      ) : item.status === "failed" ? (
        <Notice tone="warning" title="It didn't go through" role="status">
          <p>
            {problem ?? "ResearchMAP refused it."} Nothing else was changed.
          </p>
        </Notice>
      ) : OUTCOME[item.status] ? (
        <Notice
          tone={item.status === "interrupted" ? "warning" : "info"}
          title={status.label}
          role="status"
        >
          <p>{OUTCOME[item.status]}</p>
        </Notice>
      ) : null}
    </div>
  );
}
