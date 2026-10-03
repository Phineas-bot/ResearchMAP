import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link, useParams } from "react-router-dom";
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
import { PageHeader } from "../../ui/PageHeader";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { StageTracker, type TrackerStage } from "../../ui/StageTracker";
import { EmptyState, Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { ExactTime } from "../../ui/When";
import type { Me } from "../identity/api";
import {
  type Batch,
  commitBatch,
  decideBatch,
  type ImportRecord,
  importKeys,
  reconcile,
  type Reconciliation,
  supersedeBatch,
  uploadRecordFile,
  validateBatch,
} from "./api";
import { VISIBILITY } from "./ImportsPage";
import {
  BATCH_STATE,
  DUPLICATE_SUBJECT,
  FILE_STATE,
  progressLabel,
  RECORD_STATUS,
  ROLE_LABEL,
  STAGES,
} from "./labels";
import { useAreas, useBatch, usePeopleSearch } from "./queries";

function useBatchUpdate(batchId: string) {
  const queryClient = useQueryClient();
  return (batch: Batch) => {
    queryClient.setQueryData(importKeys.batch(batchId), batch);
    void queryClient.invalidateQueries({ queryKey: importKeys.list() });
  };
}

function trackerStages(batch: Batch): TrackerStage[] {
  const reached =
    batch.state === "SUPERSEDED"
      ? STAGES.length - 1
      : Math.max(
          0,
          STAGES.findIndex(
            (stage) =>
              stage.key ===
              (batch.state === "REJECTED" ? "VALIDATED" : batch.state),
          ),
        );
  return STAGES.map((stage, index) => ({
    key: stage.key,
    label: stage.label,
    state:
      index < reached ? "done" : index === reached ? "current" : "upcoming",
  }));
}

const rationaleSchema = z.object({
  rationale: z
    .string()
    .trim()
    .min(10, "Explain it in at least 10 characters.")
    .max(2000, "Keep it to 2,000 characters or fewer."),
});
type RationaleValues = z.infer<typeof rationaleSchema>;

/** A rationale and one action, such as excluding a record or superseding a batch. */
function RationaleAction({
  label,
  hint,
  submitLabel,
  variant = "secondary",
  action,
  onDone,
  failure,
}: {
  label: string;
  hint: string;
  submitLabel: string;
  variant?: "secondary" | "danger";
  action: (rationale: string) => Promise<Batch>;
  onDone: (batch: Batch) => void;
  failure: string;
}) {
  const id = useId();
  const [focusKey, setFocusKey] = useState(0);
  const form = useForm<RationaleValues>({
    resolver: zodResolver(rationaleSchema),
    shouldFocusError: false,
    defaultValues: { rationale: "" },
  });
  const fields = [{ name: "rationale" as const, id, label }];
  const mutation = useMutation({
    mutationFn: (values: RationaleValues) => action(values.rationale.trim()),
    onSuccess: (batch) => {
      form.reset();
      onDone(batch);
    },
    onError: (error) => {
      if (applyServerErrors(error, form.setError, fields)) {
        setFocusKey((value) => value + 1);
      }
    },
  });
  return (
    <form
      className="form import-action"
      noValidate
      onSubmit={form.handleSubmit(
        (values) => mutation.mutate(values),
        () => setFocusKey((value) => value + 1),
      )}
    >
      <ErrorSummary
        action={submitLabel.toLowerCase()}
        items={summaryItems(form.formState.errors, fields)}
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback={failure}
      />
      <Field
        id={id}
        label={label}
        hint={hint}
        error={form.formState.errors.rationale?.message}
      >
        <textarea className="input" rows={2} {...form.register("rationale")} />
      </Field>
      <div className="form-actions">
        <Button
          type="submit"
          variant={variant}
          size="sm"
          disabled={mutation.isPending}
        >
          {mutation.isPending ? "Saving…" : submitLabel}
        </Button>
      </div>
    </form>
  );
}

function PersonMapper({
  me,
  batchId,
  record,
  email,
  onDone,
}: {
  me: Me;
  batchId: string;
  record: ImportRecord;
  email: string;
  onDone: (batch: Batch) => void;
}) {
  const id = useId();
  const [query, setQuery] = useState("");
  const people = usePeopleSearch(batchId, query);
  const mutation = useMutation({
    mutationFn: (targetId: string) =>
      reconcile(me.csrf_token, record.id, {
        kind: "PERSON",
        subject: email,
        decision: "MAPPED",
        target_id: targetId,
      }),
    onSuccess: onDone,
  });
  return (
    <div className="import-mapper">
      <Field
        id={id}
        label={`Existing account for ${email}`}
        hint="Search active accounts by name or email (at least 3 characters). Imports never create accounts."
      >
        <input
          className="input search-input"
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </Field>
      {people.data && people.data.items.length === 0 ? (
        <p className="muted">No active account matches.</p>
      ) : null}
      {people.data && people.data.items.length > 0 ? (
        <ul className="import-candidates" aria-label={`Accounts for ${email}`}>
          {people.data.items.map((person) => (
            <li key={person.id}>
              <span>
                {person.display_name}{" "}
                <span className="muted">{person.email}</span>
              </span>
              <Button
                size="sm"
                variant="secondary"
                disabled={mutation.isPending}
                onClick={() => mutation.mutate(person.id)}
              >
                Map{" "}
                <span className="visually-hidden">
                  {email} to {person.display_name}
                </span>
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
      <ProblemNotice
        error={mutation.error}
        fallback="The mapping couldn't be saved."
      />
    </div>
  );
}

function AreaMapper({
  me,
  batchId,
  record,
  label,
  onDone,
}: {
  me: Me;
  batchId: string;
  record: ImportRecord;
  label: string;
  onDone: (batch: Batch) => void;
}) {
  const id = useId();
  const areas = useAreas(batchId, true);
  const [areaId, setAreaId] = useState("");
  const mutation = useMutation({
    mutationFn: () =>
      reconcile(me.csrf_token, record.id, {
        kind: "RESEARCH_AREA",
        subject: label,
        decision: "MAPPED",
        target_id: areaId,
      }),
    onSuccess: onDone,
  });
  return (
    <div className="import-mapper">
      <Field id={id} label={`Research area for “${label}”`}>
        <SelectInput
          value={areaId}
          onChange={(event) => setAreaId(event.target.value)}
        >
          <option value="">Choose an active research area</option>
          {(areas.data?.items ?? []).map((area) => (
            <option key={area.id} value={area.id}>
              {area.display_name}
            </option>
          ))}
        </SelectInput>
      </Field>
      <Button
        size="sm"
        variant="secondary"
        disabled={!areaId || mutation.isPending}
        onClick={() => mutation.mutate()}
      >
        Map area
      </Button>
      <ProblemNotice
        error={mutation.error}
        fallback="The mapping couldn't be saved."
      />
    </div>
  );
}

function FileUpload({
  me,
  record,
  onDone,
}: {
  me: Me;
  record: ImportRecord;
  onDone: (batch: Batch) => void;
}) {
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const mutation = useMutation({
    mutationFn: (chosen: File) =>
      uploadRecordFile(me.csrf_token, record.id, chosen),
    onSuccess: (batch) => {
      setFile(null);
      onDone(batch);
    },
  });
  return (
    <div className="import-upload">
      <Field
        id={id}
        label={
          record.file.state === "MISSING"
            ? "Record file"
            : "Replace record file"
        }
        hint={`PDF or Word (.docx). Its SHA-256 must be ${record.file.declared_sha256.slice(0, 12)}…, as declared.`}
      >
        <input
          className="file-input"
          type="file"
          accept=".pdf,.docx,application/pdf"
          onChange={(event) => {
            mutation.reset();
            setFile(event.target.files?.[0] ?? null);
          }}
        />
      </Field>
      <Button
        size="sm"
        variant="secondary"
        disabled={!file || mutation.isPending}
        onClick={() => file && mutation.mutate(file)}
      >
        {mutation.isPending ? "Uploading…" : "Upload file"}
      </Button>
      <ProblemNotice
        error={mutation.error}
        fallback="The file couldn't be uploaded."
      />
    </div>
  );
}

function RecordPanel({
  me,
  batch,
  record,
}: {
  me: Me;
  batch: Batch;
  record: ImportRecord;
}) {
  const update = useBatchUpdate(batch.id);
  const status = RECORD_STATUS[record.status];
  const file = FILE_STATE[record.file.state];
  const editable = batch.can.stage;
  const excluded = record.status === "EXCLUDED";

  function decide(body: Reconciliation) {
    return reconcile(me.csrf_token, record.id, body);
  }

  return (
    <li className="panel import-record">
      <div className="panel__head import-record__head">
        <h3>
          <span className="mono">{record.source_id}</span> {record.title}
        </h3>
        <span className="import-record__badges">
          <Badge tone={status.tone}>{status.label}</Badge>
          <Badge tone={file.tone}>{file.label}</Badge>
        </span>
      </div>
      <div className="panel__body import-record__body">
        <dl className="facts">
          <dt>Research</dt>
          <dd>
            {record.research_type.replaceAll("_", " ").toLowerCase()},{" "}
            {record.academic_year}, {record.work_status}
          </dd>
          {record.people.map((person) => (
            <div key={`${person.role}-${person.email}`} className="facts__pair">
              <dt>{ROLE_LABEL[person.role]}</dt>
              <dd>
                {person.name} <span className="muted">{person.email}</span>
                {person.account ? (
                  <> → {person.account.display_name}</>
                ) : (
                  <span className="muted"> → no account yet</span>
                )}
              </dd>
            </div>
          ))}
          <dt>Research areas</dt>
          <dd>
            {record.research_areas.length === 0
              ? "None"
              : record.research_areas
                  .map((item) =>
                    item.area
                      ? `${item.label} → ${item.area.display_name}`
                      : `${item.label} (unmapped)`,
                  )
                  .join("; ")}
          </dd>
          <dt>File</dt>
          <dd>
            {record.file.filename}{" "}
            <span className="mono" title={record.file.declared_sha256}>
              {record.file.declared_sha256.slice(0, 8)}…
            </span>
          </dd>
        </dl>

        {record.issues.length > 0 ? (
          <ul
            className="checklist"
            aria-label={`Problems with ${record.source_id}`}
          >
            {record.issues.map((issue, index) => (
              <li key={`${issue.code}-${index}`} className="import-issue">
                <span>
                  <strong>Blocked:</strong> {issue.message}
                </span>
                {editable &&
                issue.code === "PERSON_UNRESOLVED" &&
                issue.subject ? (
                  <PersonMapper
                    me={me}
                    batchId={batch.id}
                    record={record}
                    email={issue.subject}
                    onDone={update}
                  />
                ) : null}
                {editable &&
                issue.code === "AREA_UNRESOLVED" &&
                issue.subject ? (
                  <AreaMapper
                    me={me}
                    batchId={batch.id}
                    record={record}
                    label={issue.subject}
                    onDone={update}
                  />
                ) : null}
                {editable && issue.code in DUPLICATE_SUBJECT ? (
                  <RationaleAction
                    label="Why it isn't a duplicate"
                    hint="Recorded with your name as reconciliation evidence."
                    submitLabel="Not a duplicate"
                    action={(rationale) =>
                      decide({
                        kind: "DUPLICATE",
                        subject: DUPLICATE_SUBJECT[issue.code],
                        decision: "NOT_DUPLICATE",
                        rationale,
                      })
                    }
                    onDone={update}
                    failure="The decision couldn't be saved."
                  />
                ) : null}
              </li>
            ))}
          </ul>
        ) : null}

        {record.result ? (
          <dl className="facts import-result">
            <dt>Research work</dt>
            <dd>
              <Link to={`/research-works/${record.result.research_work_id}`}>
                Open the imported work
              </Link>
            </dd>
            {(
              [
                ["Text processing", record.result.processing],
                ["Search index", record.result.search],
                ["Graph projection", record.result.graph],
              ] as const
            ).map(([name, value]) => {
              const progress = progressLabel(value);
              return (
                <div key={name} className="facts__pair">
                  <dt>{name}</dt>
                  <dd>
                    <Badge tone={progress.tone}>{progress.label}</Badge>
                  </dd>
                </div>
              );
            })}
          </dl>
        ) : null}

        {editable && !excluded ? (
          <FileUpload me={me} record={record} onDone={update} />
        ) : null}
        {editable ? (
          excluded ? (
            <Button
              size="sm"
              variant="ghost"
              onClick={() =>
                void decide({
                  kind: "RECORD",
                  subject: "record",
                  decision: "INCLUDED",
                }).then(update)
              }
            >
              Include again
            </Button>
          ) : (
            <RationaleAction
              label="Why to exclude this record"
              hint="Excluded records are never committed and stay in the report."
              submitLabel="Exclude record"
              variant="danger"
              action={(rationale) =>
                decide({
                  kind: "RECORD",
                  subject: "record",
                  decision: "EXCLUDED",
                  rationale,
                })
              }
              onDone={update}
              failure="The exclusion couldn't be saved."
            />
          )
        ) : null}
      </div>
    </li>
  );
}

const decisionSchema = z.object({
  outcome: z.enum(["APPROVED", "REJECTED"]),
  rationale: rationaleSchema.shape.rationale,
});
type DecisionValues = z.infer<typeof decisionSchema>;

function DecisionForm({ me, batch }: { me: Me; batch: Batch }) {
  const rationaleId = useId();
  const update = useBatchUpdate(batch.id);
  const attempt = useRef<string | null>(null);
  const [focusKey, setFocusKey] = useState(0);
  const form = useForm<DecisionValues>({
    resolver: zodResolver(decisionSchema),
    shouldFocusError: false,
    defaultValues: { outcome: "APPROVED", rationale: "" },
  });
  const fields = [
    { name: "rationale" as const, id: rationaleId, label: "Rationale" },
  ];
  const outcome = useWatch({ control: form.control, name: "outcome" });
  const mutation = useMutation({
    mutationFn: (values: DecisionValues) => {
      attempt.current ??= crypto.randomUUID();
      return decideBatch(me.csrf_token, batch.id, attempt.current, {
        outcome: values.outcome,
        rationale: values.rationale.trim(),
      });
    },
    onSuccess: (result) => {
      attempt.current = null;
      update(result);
    },
    onError: (error) => {
      if (applyServerErrors(error, form.setError, fields)) {
        setFocusKey((value) => value + 1);
      }
    },
  });
  return (
    <section className="panel" aria-labelledby={`${rationaleId}-title`}>
      <div className="panel__head">
        <h2 id={`${rationaleId}-title`}>Approval</h2>
      </div>
      <form
        className="panel__body form"
        noValidate
        onSubmit={form.handleSubmit(
          (values) => mutation.mutate(values),
          () => setFocusKey((value) => value + 1),
        )}
      >
        <ErrorSummary
          action="recording the decision"
          items={summaryItems(form.formState.errors, fields)}
          focusKey={focusKey}
        />
        <ProblemNotice
          error={formLevelError(mutation.error)}
          fallback="The decision couldn't be recorded. Nothing was imported."
        />
        <SegmentedControl
          label="Decision"
          value={outcome}
          options={[
            { value: "APPROVED", label: "Approve" },
            { value: "REJECTED", label: "Reject" },
          ]}
          onValueChange={(value) => {
            attempt.current = null;
            form.setValue("outcome", value, { shouldValidate: true });
          }}
        />
        <Field
          id={rationaleId}
          label="Rationale"
          hint="Required. It is kept with this exact validation report."
          error={form.formState.errors.rationale?.message}
        >
          <textarea
            className="input input--writing"
            rows={4}
            {...form.register("rationale")}
          />
        </Field>
        <Notice
          tone={outcome === "APPROVED" ? "warning" : "info"}
          title={
            outcome === "APPROVED"
              ? "Approval lets the research administrator commit this exact report."
              : "Rejection returns the batch for correction."
          }
        >
          {outcome === "APPROVED"
            ? "Commit creates internal research records for the valid records only. Any later change needs a new validation and approval."
            : "Nothing is imported. The decision and its rationale are kept."}
        </Notice>
        <div className="form-actions">
          <Button type="submit" variant="primary" disabled={mutation.isPending}>
            {mutation.isPending
              ? "Recording…"
              : outcome === "APPROVED"
                ? "Approve batch"
                : "Reject batch"}
          </Button>
        </div>
      </form>
    </section>
  );
}

function AdministratorActions({ me, batch }: { me: Me; batch: Batch }) {
  const update = useBatchUpdate(batch.id);
  const validation = useMutation({
    mutationFn: () => validateBatch(me.csrf_token, batch.id),
    onSuccess: update,
  });
  const commit = useMutation({
    mutationFn: () => commitBatch(me.csrf_token, batch.id),
    onSuccess: update,
  });
  if (!batch.can.validation && !batch.can.commit && !batch.can.supersede)
    return null;
  return (
    <section className="panel" aria-labelledby="import-actions-title">
      <div className="panel__head">
        <h2 id="import-actions-title">Next step</h2>
      </div>
      <div className="panel__body import-actions">
        {batch.can.validation ? (
          <div>
            <Button
              variant={batch.state === "STAGED" ? "primary" : "secondary"}
              disabled={validation.isPending}
              onClick={() => validation.mutate()}
            >
              {validation.isPending ? "Validating…" : "Validate batch"}
            </Button>
            <p className="muted">
              Checks every record against current accounts, research areas and
              existing research. The same input always gives the same report.
            </p>
            <ProblemNotice
              error={validation.error}
              fallback="The batch couldn't be validated."
            />
          </div>
        ) : null}
        {batch.can.commit ? (
          <div>
            <Notice
              tone="warning"
              title="Commit creates internal research records."
            >
              One transaction: either every valid record is imported or none is.
              Records stay internal; publication still needs its own approval.
            </Notice>
            <Button
              variant="primary"
              disabled={commit.isPending}
              onClick={() => commit.mutate()}
            >
              {commit.isPending ? "Committing…" : "Commit batch"}
            </Button>
            <ProblemNotice
              error={commit.error}
              fallback="The batch couldn't be committed. Nothing was imported."
            />
          </div>
        ) : null}
        {batch.can.supersede ? (
          <RationaleAction
            label="Why this batch is superseded"
            hint="Nothing is deleted: its records stay and are corrected through normal workflows."
            submitLabel="Mark superseded"
            action={(rationale) =>
              supersedeBatch(me.csrf_token, batch.id, rationale)
            }
            onDone={update}
            failure="The batch couldn't be marked superseded."
          />
        ) : null}
      </div>
    </section>
  );
}

/** One historical import batch: report, reconciliation, approval and commit (RM-082). */
export function ImportBatchPage({ me }: { me: Me }) {
  const { batchId = "" } = useParams();
  const batch = useBatch(batchId);

  if (batch.isPending) {
    return (
      <div className="page">
        <Skeleton label="Loading the import batch…" rows={4} />
      </div>
    );
  }
  if (batch.isError) {
    return (
      <div className="page">
        <ProblemNotice
          variant="page"
          title="This import batch couldn't be opened"
          error={batch.error}
          fallback="It may not exist, or your active role can't see it."
          onRetry={() => void batch.refetch()}
        />
      </div>
    );
  }
  const data = batch.data;
  const state = BATCH_STATE[data.state];
  return (
    <div className="page imports-page">
      <PageHeader
        breadcrumb={[
          { label: "Historical import", to: "/imports" },
          { label: data.label },
        ]}
        title={data.label}
        description={VISIBILITY}
        meta={
          <>
            <Badge tone={state.tone}>{state.label}</Badge>{" "}
            {data.department.name} · {data.record_count.toLocaleString("en-GB")}{" "}
            records · staged by {data.created_by.display_name},{" "}
            <ExactTime value={data.created_at} />
          </>
        }
      />
      <StageTracker label="Import progress" stages={trackerStages(data)} />
      {data.state === "REJECTED" && data.approval ? (
        <Notice
          tone="warning"
          title={`Rejected by ${data.approval.decided_by.display_name}`}
        >
          {data.approval.rationale}
        </Notice>
      ) : null}
      {data.state === "SUPERSEDED" ? (
        <Notice tone="info" title="This batch is superseded">
          {data.supersession_rationale} Its records remain and are corrected
          through normal workflows.
        </Notice>
      ) : null}

      <section className="panel" aria-labelledby="import-dry-run-title">
        <div className="panel__head">
          <h2 id="import-dry-run-title">
            {data.state === "COMMITTED" || data.state === "SUPERSEDED"
              ? "Committed"
              : "Dry run"}
          </h2>
        </div>
        <dl className="panel__body facts">
          <dt>Research works</dt>
          <dd className="num">{data.dry_run.research_works}</dd>
          <dt>Documents</dt>
          <dd className="num">{data.dry_run.documents}</dd>
          <dt>Co-researchers</dt>
          <dd className="num">{data.dry_run.co_researchers}</dd>
          <dt>Supervisors</dt>
          <dd className="num">{data.dry_run.supervisors}</dd>
          <dt>Research-area links</dt>
          <dd className="num">{data.dry_run.research_area_links}</dd>
          <dt>Excluded, blocked, not validated</dt>
          <dd className="num">
            {data.dry_run.excluded}, {data.dry_run.blocked},{" "}
            {data.dry_run.pending}
          </dd>
          {data.validation_digest ? (
            <>
              <dt>Report digest</dt>
              <dd>
                <span className="mono" title={data.validation_digest}>
                  {data.validation_digest.slice(0, 12)}…
                </span>
              </dd>
            </>
          ) : null}
          {data.approval?.outcome === "APPROVED" ? (
            <>
              <dt>Approved by</dt>
              <dd>
                {data.approval.decided_by.display_name},{" "}
                <ExactTime value={data.approval.decided_at} />
              </dd>
            </>
          ) : null}
          {data.committed_by && data.committed_at ? (
            <>
              <dt>Committed by</dt>
              <dd>
                {data.committed_by.display_name},{" "}
                <ExactTime value={data.committed_at} />
              </dd>
            </>
          ) : null}
        </dl>
      </section>

      <AdministratorActions me={me} batch={data} />
      {data.can.decide ? <DecisionForm me={me} batch={data} /> : null}

      <section aria-labelledby="import-records-title">
        <h2 id="import-records-title">Records</h2>
        {data.records.length === 0 ? (
          <EmptyState icon="doc" title="No records" />
        ) : (
          <ol className="import-records" aria-label="Records in this batch">
            {data.records.map((record) => (
              <RecordPanel
                key={record.id}
                me={me}
                batch={data}
                record={record}
              />
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}
