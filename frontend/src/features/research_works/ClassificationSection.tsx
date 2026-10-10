import { zodResolver } from "@hookform/resolvers/zod";
import {
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useId, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field, SelectInput } from "../../ui/Field";
import {
  applyServerErrors,
  formLevelError,
  summaryItems,
} from "../../ui/forms";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { ProblemNotice, Skeleton } from "../../ui/States";
import type { BadgeTone } from "../../ui/status";
import { When } from "../../ui/When";
import { assistanceKeys, getVersionAssistance } from "../ai_assistance/api";
import { useAssistanceStatus } from "../ai_assistance/queries";
import type { Me } from "../identity/api";
import { useSubmissions } from "../submissions/queries";
import {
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
  { title: string; singular: string; verified: string; hint: string }
> = {
  "research-areas": {
    title: "Research areas",
    singular: "research area",
    verified: "Verified research areas",
    hint: "From the institution's active list. The work's supervisor verifies each proposal.",
  },
  technologies: {
    title: "Technologies",
    singular: "technology",
    verified: "Verified technologies",
    hint: "From the institution's active list. A technology counts as soon as you propose it.",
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
 * only fill in the proposal form; a person still proposes, and the supervisor verifies.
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

const decisionSchema = z.object({
  decision: z.enum(["VERIFY", "REJECT"]),
  note: z
    .string()
    .trim()
    .max(NOTE_MAX, "Keep the note to 500 characters or fewer."),
});
type DecisionValues = z.infer<typeof decisionSchema>;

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
  const [focusKey, setFocusKey] = useState(0);
  const form = useForm<DecisionValues>({
    resolver: zodResolver(decisionSchema),
    shouldFocusError: false,
    defaultValues: {
      decision: entry.state === "VERIFIED" ? "REJECT" : "VERIFY",
      note: "",
    },
  });
  const fields = [{ name: "note" as const, id: noteId, label: "Note" }];
  const decision = useWatch({ control: form.control, name: "decision" });
  const note = useWatch({ control: form.control, name: "note" });
  const mutation = useMutation({
    mutationFn: (values: DecisionValues) =>
      decideClassification(me.csrf_token, workId, entry, {
        decision: values.decision,
        note: values.note || null,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: classificationKeys.work(workId),
      });
      onDone();
    },
    onError: (error) => {
      if (applyServerErrors(error, form.setError, fields)) {
        setFocusKey((count) => count + 1);
      }
    },
  });

  return (
    <form
      className="form classification-decision"
      noValidate
      aria-label={`Decide on ${entry.term.name}`}
      onSubmit={form.handleSubmit(
        (values) => mutation.mutate(values),
        () => setFocusKey((count) => count + 1),
      )}
    >
      <ErrorSummary
        action="recording the decision"
        items={summaryItems(form.formState.errors, fields)}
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
          form.setValue("decision", next);
          mutation.reset();
        }}
      />
      <Field
        id={noteId}
        label="Note (optional)"
        hint="It stays with the decision."
        error={form.formState.errors.note?.message}
        aside={
          <span className="num">
            {note.trim().length.toLocaleString("en-GB")} of {NOTE_MAX}
          </span>
        }
      >
        <textarea className="input" rows={2} {...form.register("note")} />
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
        {entry.decided_by &&
        entry.decided_at &&
        entry.kind !== "technologies" ? (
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

const PROPOSAL_SCHEMAS: Record<
  ClassificationKind,
  z.ZodType<{ term_id: string }, { term_id: string }>
> = {
  "research-areas": z.object({
    term_id: z.string().min(1, "Choose a research area to propose."),
  }),
  technologies: z.object({
    term_id: z.string().min(1, "Choose a technology to propose."),
  }),
};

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
  const [focusKey, setFocusKey] = useState(0);
  const { singular } = KINDS[kind];
  const form = useForm<{ term_id: string }>({
    resolver: zodResolver(PROPOSAL_SCHEMAS[kind]),
    shouldFocusError: false,
    defaultValues: { term_id: "" },
  });
  const fields = [
    { name: "term_id" as const, id: selectId, label: `Propose a ${singular}` },
  ];
  const mutation = useMutation({
    mutationFn: (values: { term_id: string }) =>
      proposeClassification(me.csrf_token, workId, {
        kind,
        term_id: values.term_id,
      }),
    onSuccess: () => {
      form.reset({ term_id: "" });
      void queryClient.invalidateQueries({
        queryKey: classificationKeys.work(workId),
      });
    },
    onError: (error) => {
      if (applyServerErrors(error, form.setError, fields)) {
        setFocusKey((count) => count + 1);
      }
    },
  });
  const offered = suggestions.filter((item) =>
    options.some((option) => option.id === item.id),
  );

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
      onSubmit={form.handleSubmit(
        (values) => mutation.mutate(values),
        () => setFocusKey((count) => count + 1),
      )}
    >
      <ErrorSummary
        action="proposing"
        items={summaryItems(form.formState.errors, fields)}
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The proposal couldn't be recorded. Nothing was changed."
      />
      <Field
        id={selectId}
        label={`Propose a ${singular}`}
        hint={KINDS[kind].hint}
        error={form.formState.errors.term_id?.message}
      >
        <SelectInput {...form.register("term_id")}>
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
                form.setValue("term_id", item.id);
                form.clearErrors();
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
  awaitingSupervisor,
}: {
  me: Me;
  workId: string;
  kind: ClassificationKind;
  entries: ClassificationEntry[];
  options: TermOption[];
  suggestions: TermOption[];
  canPropose: boolean;
  canDecide: boolean;
  awaitingSupervisor: boolean;
}) {
  const titleId = useId();
  const labels = KINDS[kind];
  const verified = entries.filter((entry) => entry.state === "VERIFIED");
  const present = new Set(entries.map((entry) => entry.term.id));
  const waiting =
    awaitingSupervisor && entries.some((entry) => entry.state === "UNVERIFIED");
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
      {waiting ? (
        <p className="muted">
          No supervisor is assigned to this work yet, so these proposals wait.
          The supervisor verifies them once assigned.
        </p>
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
 * What the work is about (RM-096, RM-101). Its researchers propose research areas and
 * technologies. A technology is verified when proposed; the work's assigned supervisor
 * verifies or rejects each research area. Only verified ones count in coverage, the
 * graph, area exploration and publication.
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
            awaitingSupervisor={found.data.awaiting_supervisor}
          />
          <KindPanel
            me={me}
            workId={workId}
            kind="technologies"
            entries={found.data.technologies}
            options={found.data.options.technologies}
            suggestions={[]}
            canPropose={found.data.can_propose}
            canDecide={false}
            awaitingSupervisor={false}
          />
          <p className="muted classification-note">
            {found.data.can_decide
              ? "As the work's supervisor, you can verify or reject each research area, and reconsider a decision later. Technologies count as soon as they're proposed. Only verified entries count in coverage, the research graph and publication."
              : found.data.can_propose
                ? "The work's supervisor verifies each research area; technologies count as soon as you propose them. Only verified entries count in coverage, the research graph and publication."
                : "Only verified entries count in coverage, the research graph and publication."}
          </p>
        </>
      )}
    </section>
  );
}
