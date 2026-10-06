import {
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { type FormEvent, useId, useState } from "react";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field, SelectInput } from "../../ui/Field";
import { formLevelError } from "../../ui/forms";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { ProblemNotice, Skeleton } from "../../ui/States";
import type { BadgeTone } from "../../ui/status";
import { When } from "../../ui/When";
import { assistanceKeys, getVersionAssistance } from "../ai_assistance/api";
import { useAssistanceStatus } from "../ai_assistance/queries";
import type { Me } from "../identity/api";
import { useSubmissions } from "../submissions/queries";
import {
  type ClassificationDecision,
  type ClassificationEntry,
  type ClassificationKind,
  classificationKeys,
  decideClassification,
  getClassifications,
  proposeClassification,
  type TermOption,
  withdrawClassification,
} from "./classificationApi";

const NOTE_MAX = 500;

const KINDS: Record<
  ClassificationKind,
  { title: string; singular: string; verified: string }
> = {
  "research-areas": {
    title: "Research areas",
    singular: "research area",
    verified: "Verified research areas",
  },
  technologies: {
    title: "Technologies",
    singular: "technology",
    verified: "Verified technologies",
  },
};

const STATE: Record<
  ClassificationEntry["state"],
  { label: string; tone: BadgeTone }
> = {
  UNVERIFIED: { label: "Awaiting verification", tone: "info" },
  VERIFIED: { label: "Verified", tone: "success" },
  REJECTED: { label: "Rejected", tone: "danger" },
};

/**
 * Research areas from current, cited AI reports on the work's versions (RM-081). They
 * only fill in the proposal form; a person still proposes, and staff still verify.
 */
function useAreaSuggestions(workId: string, enabled: boolean): TermOption[] {
  const status = useAssistanceStatus();
  const assisted =
    enabled && status.data !== undefined && status.data.state !== "disabled";
  const submissions = useSubmissions(workId);
  const versionIds = assisted
    ? (submissions.data?.items ?? []).flatMap((item) =>
        item.versions
          .filter((version) => version.scan_status === "CLEAN")
          .map((version) => version.id),
      )
    : [];
  const reports = useQueries({
    queries: versionIds.map((versionId) => ({
      queryKey: assistanceKeys.version(versionId),
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        getVersionAssistance(versionId, signal),
    })),
  });
  const found = new Map<string, TermOption>();
  for (const result of reports) {
    for (const report of result.data?.items ?? []) {
      if (report.task !== "RESEARCH_AREAS" || report.status !== "COMPLETE")
        continue;
      if (report.stale) continue;
      for (const claim of report.claims) {
        if (claim.support === "SUPPORTED" && claim.research_area) {
          found.set(claim.research_area.id, claim.research_area);
        }
      }
    }
  }
  return [...found.values()];
}

function DecisionForm({
  me,
  workId,
  entry,
  onDone,
}: {
  me: Me;
  workId: string;
  entry: ClassificationEntry;
  onDone: () => void;
}) {
  const noteId = useId();
  const queryClient = useQueryClient();
  const [decision, setDecision] = useState<ClassificationDecision>(
    entry.state === "VERIFIED" ? "REJECT" : "VERIFY",
  );
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [focusKey, setFocusKey] = useState(0);
  const mutation = useMutation({
    mutationFn: () =>
      decideClassification(me.csrf_token, workId, entry, {
        decision,
        note: note.trim() || null,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: classificationKeys.work(workId),
      });
      onDone();
    },
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (note.trim().length > NOTE_MAX) {
      setProblem("Keep the note to 500 characters or fewer.");
      setFocusKey((count) => count + 1);
      return;
    }
    setProblem(null);
    mutation.mutate();
  }

  return (
    <form
      className="form classification-decision"
      noValidate
      aria-label={`Decide on ${entry.term.name}`}
      onSubmit={submit}
    >
      <ErrorSummary
        action="recording the decision"
        items={
          problem ? [{ fieldId: noteId, label: "Note", message: problem }] : []
        }
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The decision couldn't be recorded. Nothing was changed."
      />
      <SegmentedControl
        label="Decision"
        value={decision}
        options={[
          { value: "VERIFY" as const, label: "Verify" },
          { value: "REJECT" as const, label: "Reject" },
        ]}
        onValueChange={(next) => {
          setDecision(next);
          mutation.reset();
        }}
      />
      <Field
        id={noteId}
        label="Note (optional)"
        hint="It stays with the decision."
        error={problem ?? undefined}
        aside={
          <span className="num">
            {note.trim().length.toLocaleString("en-GB")} of {NOTE_MAX}
          </span>
        }
      >
        <textarea
          className="input"
          rows={2}
          value={note}
          onChange={(event) => {
            setNote(event.target.value);
            setProblem(null);
            mutation.reset();
          }}
        />
      </Field>
      <div className="form-actions">
        <Button variant="secondary" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          {mutation.isPending
            ? "Saving…"
            : decision === "VERIFY"
              ? "Verify"
              : "Reject"}
        </Button>
      </div>
    </form>
  );
}

function EntryRow({
  me,
  workId,
  entry,
  canDecide,
  canWithdraw,
}: {
  me: Me;
  workId: string;
  entry: ClassificationEntry;
  canDecide: boolean;
  canWithdraw: boolean;
}) {
  const [deciding, setDeciding] = useState(false);
  const queryClient = useQueryClient();
  const withdrawal = useMutation({
    mutationFn: () => withdrawClassification(me.csrf_token, workId, entry),
    onSuccess: () =>
      void queryClient.invalidateQueries({
        queryKey: classificationKeys.work(workId),
      }),
  });
  const state = STATE[entry.state];
  return (
    <li className="classification-entry">
      <span className="classification-entry__line">
        <strong>{entry.term.name}</strong>
        <Badge tone={state.tone}>{state.label}</Badge>
        {entry.term.active ? null : <Badge tone="neutral">Inactive term</Badge>}
      </span>
      <span className="muted classification-entry__meta">
        {entry.proposed_by ? (
          <>
            Proposed by {entry.proposed_by.display_name},{" "}
            <When value={entry.proposed_at} />
          </>
        ) : (
          "Recorded from the historical import"
        )}
        {entry.decided_by && entry.decided_at ? (
          <>
            {" "}
            · {entry.state === "REJECTED" ? "Rejected" : "Verified"} by{" "}
            {entry.decided_by.display_name}, <When value={entry.decided_at} />
          </>
        ) : null}
        {entry.note ? ` · “${entry.note}”` : null}
      </span>
      {canDecide && !deciding ? (
        <span className="classification-entry__actions">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setDeciding(true)}
          >
            {entry.state === "UNVERIFIED" ? "Decide" : "Reconsider"}{" "}
            <span className="visually-hidden">{entry.term.name}</span>
          </Button>
        </span>
      ) : null}
      {canWithdraw && entry.state === "UNVERIFIED" ? (
        <span className="classification-entry__actions">
          <Button
            variant="ghost"
            size="sm"
            disabled={withdrawal.isPending}
            onClick={() => withdrawal.mutate()}
          >
            Withdraw <span className="visually-hidden">{entry.term.name}</span>
          </Button>
        </span>
      ) : null}
      <ProblemNotice
        error={withdrawal.error}
        fallback="The proposal couldn't be withdrawn. Nothing was changed."
      />
      {deciding ? (
        <DecisionForm
          me={me}
          workId={workId}
          entry={entry}
          onDone={() => setDeciding(false)}
        />
      ) : null}
    </li>
  );
}

function ProposeForm({
  me,
  workId,
  kind,
  options,
  suggestions,
}: {
  me: Me;
  workId: string;
  kind: ClassificationKind;
  options: TermOption[];
  suggestions: TermOption[];
}) {
  const selectId = useId();
  const queryClient = useQueryClient();
  const [termId, setTermId] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [focusKey, setFocusKey] = useState(0);
  const { singular } = KINDS[kind];
  const mutation = useMutation({
    mutationFn: () =>
      proposeClassification(me.csrf_token, workId, { kind, term_id: termId }),
    onSuccess: () => {
      setTermId("");
      void queryClient.invalidateQueries({
        queryKey: classificationKeys.work(workId),
      });
    },
  });
  const offered = suggestions.filter((item) =>
    options.some((option) => option.id === item.id),
  );

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!termId) {
      setProblem(`Choose a ${singular} to propose.`);
      setFocusKey((count) => count + 1);
      return;
    }
    setProblem(null);
    mutation.mutate();
  }

  if (options.length === 0) {
    return (
      <p className="muted">
        Every active {singular} is already proposed or decided for this work.
      </p>
    );
  }
  return (
    <form
      className="form classification-propose"
      noValidate
      aria-label={`Propose a ${singular}`}
      onSubmit={submit}
    >
      <ErrorSummary
        action="proposing"
        items={
          problem
            ? [{ fieldId: selectId, label: "Proposal", message: problem }]
            : []
        }
        focusKey={focusKey}
      />
      <ProblemNotice
        error={mutation.error}
        fallback="The proposal couldn't be recorded. Nothing was changed."
      />
      <Field
        id={selectId}
        label={`Propose a ${singular}`}
        hint="From the institution's active list. Staff verify each proposal."
        error={problem ?? undefined}
      >
        <SelectInput
          value={termId}
          onChange={(event) => {
            setTermId(event.target.value);
            setProblem(null);
            mutation.reset();
          }}
        >
          <option value="">Choose…</option>
          {options.map((option) => (
            <option key={option.id} value={option.id}>
              {option.name}
            </option>
          ))}
        </SelectInput>
      </Field>
      {offered.length > 0 ? (
        <p className="classification-propose__suggestions">
          <span className="muted">AI suggestions:</span>
          {offered.map((item) => (
            <Button
              key={item.id}
              variant="advisory"
              size="sm"
              onClick={() => {
                setTermId(item.id);
                setProblem(null);
                mutation.reset();
              }}
            >
              Use suggestion<span className="visually-hidden">:</span>{" "}
              {item.name}
            </Button>
          ))}
          <span className="muted">
            A suggestion only fills in the choice. Nothing is proposed until you
            select Propose.
          </span>
        </p>
      ) : null}
      <div className="form-actions">
        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          {mutation.isPending ? "Proposing…" : "Propose"}
        </Button>
      </div>
    </form>
  );
}

function KindPanel({
  me,
  workId,
  kind,
  entries,
  options,
  suggestions,
  canPropose,
  canDecide,
}: {
  me: Me;
  workId: string;
  kind: ClassificationKind;
  entries: ClassificationEntry[];
  options: TermOption[];
  suggestions: TermOption[];
  canPropose: boolean;
  canDecide: boolean;
}) {
  const titleId = useId();
  const labels = KINDS[kind];
  const verified = entries.filter((entry) => entry.state === "VERIFIED");
  const present = new Set(entries.map((entry) => entry.term.id));
  return (
    <section className="panel classification-panel" aria-labelledby={titleId}>
      <h3 id={titleId} className="classification-panel__title">
        {labels.title}
      </h3>
      <dl className="facts">
        <dt>{labels.verified}</dt>
        <dd>
          {verified.length > 0 ? (
            verified.map((entry) => entry.term.name).join(", ")
          ) : (
            <span className="muted">None verified yet</span>
          )}
        </dd>
      </dl>
      {entries.length > 0 ? (
        <ul className="classification-entries" aria-label={labels.title}>
          {entries.map((entry) => (
            <EntryRow
              key={entry.id}
              me={me}
              workId={workId}
              entry={entry}
              canDecide={canDecide}
              canWithdraw={canPropose}
            />
          ))}
        </ul>
      ) : null}
      {canPropose ? (
        <ProposeForm
          me={me}
          workId={workId}
          kind={kind}
          options={options.filter((option) => !present.has(option.id))}
          suggestions={suggestions}
        />
      ) : null}
    </section>
  );
}

/**
 * What the work is about (RM-096). Its researchers propose research areas and
 * technologies; scoped staff verify or reject each one. Only verified ones count in
 * coverage, the graph, area exploration and publication.
 */
export function ClassificationSection({
  me,
  workId,
}: {
  me: Me;
  workId: string;
}) {
  const titleId = useId();
  const found = useQuery({
    queryKey: classificationKeys.work(workId),
    queryFn: ({ signal }) => getClassifications(workId, signal),
    retry: false,
  });
  const suggestions = useAreaSuggestions(
    workId,
    found.data?.can_propose ?? false,
  );

  return (
    <section className="section" aria-labelledby={titleId}>
      <h2 id={titleId} className="section__title">
        Research classification
      </h2>
      {found.isPending ? (
        <Skeleton label="Loading the research classification…" rows={2} />
      ) : found.isError ? (
        <ProblemNotice
          error={found.error}
          title="The research classification couldn't be loaded"
          fallback="Nothing was changed. Try again in a moment."
          onRetry={() => void found.refetch()}
        />
      ) : (
        <>
          <KindPanel
            me={me}
            workId={workId}
            kind="research-areas"
            entries={found.data.research_areas}
            options={found.data.options.research_areas}
            suggestions={suggestions}
            canPropose={found.data.can_propose}
            canDecide={found.data.can_decide}
          />
          <KindPanel
            me={me}
            workId={workId}
            kind="technologies"
            entries={found.data.technologies}
            options={found.data.options.technologies}
            suggestions={[]}
            canPropose={found.data.can_propose}
            canDecide={found.data.can_decide}
          />
          <p className="muted classification-note">
            {found.data.can_decide
              ? "You can verify or reject each entry, and reconsider a decision later. Only verified entries count in coverage, the research graph and publication."
              : found.data.can_propose
                ? "Staff verify each proposal. Only verified entries count in coverage, the research graph and publication."
                : "Only verified entries count in coverage, the research graph and publication."}
          </p>
        </>
      )}
    </section>
  );
}
