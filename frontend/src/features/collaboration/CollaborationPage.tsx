import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { isApiProblemError } from "../../api/client";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { cx } from "../../ui/cx";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field } from "../../ui/Field";
import { formLevelError, serverFieldErrors } from "../../ui/forms";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { EmptyState, Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { Timeline, type TimelineEntry } from "../../ui/Timeline";
import { ExactTime, Rev, When } from "../../ui/When";
import { initialsOf } from "../identity/actions";
import type { Me } from "../identity/api";
import {
  type Box,
  type CollaborationRequest,
  collaborationKeys,
  type Decision,
  decideRequest,
  getInbox,
  getRequest,
  withdrawRequest,
} from "./api";
import {
  counterpartOf,
  KIND_TITLE,
  nextStep,
  openQuestion,
  requestSentence,
  statusOf,
  transitionTitle,
  visibilityLine,
} from "./wording";

const BOXES: readonly { value: Box; label: string }[] = [
  { value: "all", label: "All" },
  { value: "received", label: "Received" },
  { value: "sent", label: "Sent" },
];
const NOTE_MAX = 500;
// Problems that mean the request changed under the reader: show it again.
const STALE_CODES = new Set([
  "collaboration_request_changed",
  "collaboration_request_closed",
  "collaboration_awaiting_clarification",
  "collaboration_clarification_limit",
]);

function RequestRow({
  request,
  box,
  selected,
}: {
  request: CollaborationRequest;
  box: Box;
  selected: boolean;
}) {
  const status = statusOf(request);
  return (
    <li
      className={cx(
        "rows__row",
        "request-row",
        selected && "request-row--selected",
      )}
    >
      <div className="request-row__text">
        <span className="request-row__direction">
          {request.direction === "RECEIVED" ? "Received" : "Sent"}
        </span>
        <Link
          to={`/collaboration?box=${box}&request=${request.id}`}
          className="request-row__link"
          aria-current={selected ? "true" : undefined}
        >
          {requestSentence(request)}
        </Link>
      </div>
      <div className="request-row__status">
        <Badge tone={status.tone}>{status.label}</Badge>
      </div>
      <div className="muted request-row__change">
        <span className="visually-hidden">Last change: </span>
        <When value={request.updated_at} />
      </div>
    </li>
  );
}

function RequestFacts({ request }: { request: CollaborationRequest }) {
  const { revision } = request;
  return (
    <dl className="facts request-facts">
      <dt>Proposal</dt>
      <dd>{revision.summary}</dd>
      <dt>Plan</dt>
      <dd>{revision.plan}</dd>
      <dt>Asks for</dt>
      <dd>{revision.asks_for}</dd>
      {request.output ? (
        <>
          <dt>Output</dt>
          <dd>{request.output.title}</dd>
        </>
      ) : null}
      <dt>Revision</dt>
      <dd>
        <Rev n={revision.number} />
      </dd>
    </dl>
  );
}

function History({ me, request }: { me: Me; request: CollaborationRequest }) {
  const entries: TimelineEntry[] = request.history.map((step) => ({
    key: String(step.sequence),
    tone: step.action === "CLARIFICATION_REQUESTED" ? "attention" : "accent",
    title: (
      <>
        {transitionTitle(step, me.user.id)}
        {step.action === "REVISED" ? (
          <>
            {" "}
            as <Rev n={step.revision_number} />
          </>
        ) : null}
      </>
    ),
    meta: <ExactTime value={step.occurred_at} />,
    quote: step.note,
  }));
  const pending = nextStep(request);
  if (pending) {
    entries.push({
      key: "next",
      tone: "neutral",
      title: pending,
      meta: "Not recorded yet",
    });
  }
  return <Timeline label="Request history" entries={entries} />;
}

function DecisionForm({
  me,
  request,
}: {
  me: Me;
  request: CollaborationRequest;
}) {
  const noteId = useId();
  const queryClient = useQueryClient();
  const [note, setNote] = useState("");
  const [clientProblem, setClientProblem] = useState<string | null>(null);
  const [focusKey, setFocusKey] = useState(0);
  // One key per intended decision, so a retried click is recorded once.
  const attempt = useRef<{ decision: Decision; key: string } | null>(null);
  const requester = request.requester.display_name;
  const mutation = useMutation({
    mutationFn: (decision: Decision) => {
      const current =
        attempt.current?.decision === decision
          ? attempt.current
          : { decision, key: crypto.randomUUID() };
      attempt.current = current;
      return decideRequest(
        me.csrf_token,
        request.id,
        {
          decision,
          revision_number: request.revision.number,
          note: note.trim() ? note.trim() : null,
        },
        current.key,
      );
    },
    onSuccess: (updated) => {
      attempt.current = null;
      setNote("");
      queryClient.setQueryData(collaborationKeys.request(updated.id), updated);
      void queryClient.invalidateQueries({ queryKey: collaborationKeys.all });
    },
    onError: (error) => {
      if (serverFieldErrors(error).length > 0)
        setFocusKey((count) => count + 1);
      if (isApiProblemError(error) && STALE_CODES.has(error.code)) {
        attempt.current = null;
        void queryClient.invalidateQueries({ queryKey: collaborationKeys.all });
      }
    },
  });
  const serverProblem = serverFieldErrors(mutation.error)[0]?.message ?? null;
  const problem = clientProblem ?? serverProblem;

  function choose(decision: Decision) {
    const length = note.trim().length;
    const found =
      decision === "REQUEST_CLARIFICATION" && length === 0
        ? `Write the question you want ${requester} to answer.`
        : length > NOTE_MAX
          ? "Keep the note to 500 characters or fewer."
          : null;
    setClientProblem(found);
    if (found) {
      setFocusKey((count) => count + 1);
      return;
    }
    mutation.mutate(decision);
  }

  return (
    <form
      className="form request-decision"
      noValidate
      onSubmit={(event: FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        choose("ACCEPT");
      }}
    >
      <ErrorSummary
        action="recording your decision"
        items={
          problem ? [{ fieldId: noteId, label: "Note", message: problem }] : []
        }
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="Your decision couldn't be recorded. Nothing was changed."
      />
      <Field
        id={noteId}
        label={`Note to ${requester}`}
        hint={
          request.can_request_clarification
            ? "Optional when you accept or decline. Required when you ask for clarification."
            : "Optional. You have asked for clarification twice, so accept or decline now."
        }
        error={problem ?? undefined}
        aside={
          <span className="num">
            {note.trim().length.toLocaleString("en-GB")} of 500
          </span>
        }
      >
        <textarea
          className="input"
          rows={3}
          value={note}
          onChange={(event) => {
            setNote(event.target.value);
            setClientProblem(null);
          }}
        />
      </Field>
      <div className="form-actions request-decision__actions">
        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          Accept
        </Button>
        {request.can_request_clarification ? (
          <Button
            disabled={mutation.isPending}
            onClick={() => choose("REQUEST_CLARIFICATION")}
          >
            Ask for clarification
          </Button>
        ) : null}
        <Button disabled={mutation.isPending} onClick={() => choose("DECLINE")}>
          Decline
        </Button>
      </div>
      <p className="muted request-panel__small">
        Your decision and any note are recorded, and {requester} sees them here.
        Accepting does not add anyone to your research team.
      </p>
    </form>
  );
}

function RequesterActions({
  me,
  request,
}: {
  me: Me;
  request: CollaborationRequest;
}) {
  const queryClient = useQueryClient();
  const attempt = useRef<string | null>(null);
  const question = openQuestion(request);
  const mutation = useMutation({
    mutationFn: () => {
      attempt.current ??= crypto.randomUUID();
      return withdrawRequest(me.csrf_token, request.id, attempt.current);
    },
    onSuccess: (updated) => {
      attempt.current = null;
      queryClient.setQueryData(collaborationKeys.request(updated.id), updated);
      void queryClient.invalidateQueries({ queryKey: collaborationKeys.all });
    },
    onError: (error) => {
      if (isApiProblemError(error) && STALE_CODES.has(error.code)) {
        void queryClient.invalidateQueries({ queryKey: collaborationKeys.all });
      }
    },
  });
  return (
    <div className="request-panel__actions">
      {question ? (
        <Notice
          tone="warning"
          title={`${request.recipient.display_name} asked for clarification`}
        >
          Their question is in the history above. Answer it by sending a revised
          request.
        </Notice>
      ) : null}
      <ProblemNotice
        error={mutation.error}
        fallback="The request couldn't be withdrawn. Nothing was changed."
      />
      <div className="form-actions">
        {request.can_revise ? (
          <Button asChild variant="primary">
            <Link to={`/collaboration/requests/${request.id}/revise`}>
              Revise request
            </Link>
          </Button>
        ) : null}
        <Button disabled={mutation.isPending} onClick={() => mutation.mutate()}>
          {mutation.isPending ? "Withdrawing…" : "Withdraw request"}
        </Button>
      </div>
      <p className="muted request-panel__small">
        Withdrawing closes the request for good. Both of you keep its history.
      </p>
    </div>
  );
}

function RequestPanel({ me, requestId }: { me: Me; requestId: string }) {
  const titleId = useId();
  const detail = useQuery({
    queryKey: collaborationKeys.request(requestId),
    queryFn: ({ signal }) => getRequest(requestId, signal),
  });

  if (detail.isPending) {
    return (
      <section className="panel" aria-label="Request">
        <div className="panel__body">
          <Skeleton label="Loading the request…" rows={4} variant="text" />
        </div>
      </section>
    );
  }
  if (detail.isError) {
    return (
      <section className="panel" aria-label="Request">
        <div className="panel__body">
          <ProblemNotice
            error={detail.error}
            fallback="This request couldn't be loaded."
            onRetry={() => void detail.refetch()}
          />
        </div>
      </section>
    );
  }
  const request = detail.data;
  const status = statusOf(request);
  const counterpart = counterpartOf(request);
  return (
    <section className="panel request-panel" aria-labelledby={titleId}>
      <div className="panel__body request-panel__body">
        <p className="request-panel__status">
          <Badge tone={status.tone}>{status.label}</Badge>
          <span className="muted">
            {request.direction === "RECEIVED" ? "Received" : "Sent"}{" "}
            <When value={request.created_at} />
          </span>
        </p>
        <h2 id={titleId} className="request-panel__title">
          {KIND_TITLE[request.kind]}: {request.work_title}
        </h2>
        <div className="request-panel__person">
          <span className="avatar" aria-hidden="true">
            {initialsOf(counterpart.display_name)}
          </span>
          <span>
            <strong>{counterpart.display_name}</strong>
            <span className="muted request-panel__small">
              {request.direction === "RECEIVED"
                ? "Asking about your research"
                : "Lead researcher of this work"}
            </span>
          </span>
        </div>
        <RequestFacts request={request} />
        <History me={me} request={request} />
        {request.can_decide ? <DecisionForm me={me} request={request} /> : null}
        {request.can_withdraw ? (
          <RequesterActions me={me} request={request} />
        ) : null}
        <p className="request-panel__visibility">
          <Icon name="eye" size={14} />
          <span>{visibilityLine(request)}</span>
        </p>
      </div>
    </section>
  );
}

export function CollaborationPage({ me }: { me: Me }) {
  const [params, setSearchParams] = useSearchParams();
  const boxParam = params.get("box");
  const box: Box =
    boxParam === "received" || boxParam === "sent" ? boxParam : "all";
  const inbox = useQuery({
    queryKey: collaborationKeys.inbox(box),
    queryFn: ({ signal }) => getInbox(box, null, signal),
  });
  const items = inbox.data?.items ?? [];
  const selectedId = params.get("request") ?? items[0]?.id ?? null;
  const counts = inbox.data?.counts;
  const nothingAtAll = inbox.isSuccess && counts?.all === 0;

  return (
    <div className="page">
      <PageHeader
        title="Collaboration"
        description="Propose to contribute to or continue research, and answer proposals about yours. Every request and decision is recorded."
        actions={
          <Button asChild variant="primary">
            <Link to="/collaboration/new">
              <Icon name="plus" />
              New request
            </Link>
          </Button>
        }
      />

      {inbox.isPending ? (
        <Skeleton label="Loading your requests…" rows={3} />
      ) : null}

      {inbox.isError ? (
        <ProblemNotice
          variant="page"
          error={inbox.error}
          title="Your requests couldn't be loaded"
          fallback="Nothing was changed. Try again in a moment."
          onRetry={() => void inbox.refetch()}
        />
      ) : null}

      {nothingAtAll ? (
        <EmptyState
          icon="info"
          title="No collaboration requests yet"
          actions={
            <Button asChild variant="primary">
              <Link to="/collaboration/new">Find research to join</Link>
            </Button>
          }
        >
          <p>
            You can offer to contribute to active research, or ask to continue
            completed research, in your department. Requests other researchers
            send about your work appear here too.
          </p>
        </EmptyState>
      ) : null}

      {inbox.isSuccess && !nothingAtAll ? (
        <>
          <div className="list-toolbar">
            <SegmentedControl
              label="Show requests"
              value={box}
              onValueChange={(next) => setSearchParams({ box: next })}
              options={BOXES.map((option) => ({
                ...option,
                count: counts?.[option.value],
              }))}
            />
          </div>
          <div className="split">
            <div className="split__main">
              {items.length === 0 ? (
                <EmptyState
                  icon="info"
                  title={
                    box === "received"
                      ? "Nobody has sent you a request"
                      : "You haven't sent a request"
                  }
                >
                  <p>
                    {box === "received"
                      ? "Requests about research you lead appear here."
                      : "Requests you send to other researchers appear here."}
                  </p>
                </EmptyState>
              ) : (
                <div className="rows rows--requests">
                  <div className="rows__head" aria-hidden="true">
                    <span>Request</span>
                    <span>Status</span>
                    <span>Last change</span>
                  </div>
                  <ul className="rows__list" aria-label="Requests">
                    {items.map((request) => (
                      <RequestRow
                        key={request.id}
                        request={request}
                        box={box}
                        selected={request.id === selectedId}
                      />
                    ))}
                  </ul>
                </div>
              )}
              <p className="muted request-note">
                <Icon name="info" size={14} />
                <span>
                  Requests are structured, not a chat. Use Ask for clarification
                  when you need more detail.
                </span>
              </p>
            </div>
            <div className="split__aside">
              {selectedId ? (
                <RequestPanel me={me} requestId={selectedId} />
              ) : null}
            </div>
          </div>
        </>
      ) : null}
    </div>
  );
}
