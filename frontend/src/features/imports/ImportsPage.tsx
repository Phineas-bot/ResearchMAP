import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate } from "react-router-dom";
import { z } from "zod";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field, SelectInput } from "../../ui/Field";
import {
  applyServerErrors,
  formLevelError,
  serverFieldErrors,
  summaryItems,
} from "../../ui/forms";
import { PageHeader } from "../../ui/PageHeader";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { EmptyState, ProblemNotice, Skeleton } from "../../ui/States";
import { ExactTime } from "../../ui/When";
import type { Me } from "../identity/api";
import { importKeys, stageBatch } from "./api";
import { BATCH_STATE } from "./labels";
import { useBatches, useDepartments } from "./queries";
import { SpreadsheetStageForm } from "./SpreadsheetStageForm";

const MAX_MANIFEST_BYTES = 2 * 1024 * 1024;

const schema = z.object({
  department_id: z.string().min(1, "Choose the batch's department."),
  label: z
    .string()
    .trim()
    .min(3, "Name the batch in at least 3 characters.")
    .max(200, "Keep the name to 200 characters or fewer."),
});
type Values = z.infer<typeof schema>;

/** FileReader, which every browser and the test DOM support. */
function readText(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error ?? new Error("unreadable"));
    reader.readAsText(file);
  });
}

export const VISIBILITY =
  "Imported records stay internal. Only research administrators and the batch department's coordinator or faculty administrator see a batch.";

function StageBatchForm({ me }: { me: Me }) {
  const departmentId = useId();
  const labelId = useId();
  const manifestId = useId();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const departments = useDepartments();
  const attempt = useRef<string | null>(null);
  const [focusKey, setFocusKey] = useState(0);
  const [manifest, setManifest] = useState<unknown>(null);
  const [manifestError, setManifestError] = useState<string | undefined>();
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    shouldFocusError: false,
    defaultValues: { department_id: "", label: "" },
  });
  const fields = [
    { name: "department_id" as const, id: departmentId, label: "Department" },
    { name: "label" as const, id: labelId, label: "Batch name" },
  ];
  const mutation = useMutation({
    mutationFn: (values: Values) => {
      attempt.current ??= crypto.randomUUID();
      return stageBatch(me.csrf_token, attempt.current, {
        department_id: values.department_id,
        label: values.label.trim(),
        manifest,
      });
    },
    onSuccess: (batch) => {
      attempt.current = null;
      void queryClient.invalidateQueries({ queryKey: importKeys.all });
      void navigate(`/imports/${batch.id}`);
    },
    onError: (error) => {
      if (applyServerErrors(error, form.setError, fields)) {
        setFocusKey((value) => value + 1);
      }
    },
  });

  const manifestRecords =
    manifest !== null &&
    typeof manifest === "object" &&
    Array.isArray((manifest as { records?: unknown }).records)
      ? (manifest as { records: unknown[] }).records.length
      : manifest === null
        ? null
        : 0;

  async function readManifest(file: File | undefined) {
    attempt.current = null;
    mutation.reset();
    setManifest(null);
    setManifestError(undefined);
    if (!file) return;
    if (file.size > MAX_MANIFEST_BYTES) {
      setManifestError("The manifest is larger than 2 MB.");
      return;
    }
    try {
      setManifest(JSON.parse(await readText(file)) as unknown);
    } catch {
      setManifestError("The manifest isn't valid JSON.");
    }
  }

  // The server reports manifest problems by path, such as manifest.records.1.title.
  const manifestProblems = [
    ...(manifestError
      ? [{ fieldId: manifestId, label: "Manifest", message: manifestError }]
      : []),
    ...serverFieldErrors(mutation.error)
      .filter((item) => item.field.startsWith("manifest"))
      .map((item) => ({
        fieldId: manifestId,
        label: item.field.replace(/^manifest\.?/, "Manifest "),
        message: item.message,
      })),
  ];

  return (
    <form
      className="form"
      noValidate
      aria-label="Stage from a manifest"
      onSubmit={form.handleSubmit(
        (values) => {
          mutation.reset();
          if (manifest === null) {
            setManifestError(
              manifestError ?? "Choose the batch's manifest file.",
            );
            setFocusKey((value) => value + 1);
            return;
          }
          mutation.mutate(values);
        },
        () => setFocusKey((value) => value + 1),
      )}
    >
      <ErrorSummary
        action="staging the batch"
        items={[
          ...summaryItems(form.formState.errors, fields),
          ...manifestProblems,
        ]}
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The batch couldn't be staged. Nothing was recorded."
      />
      <Field
        id={departmentId}
        label="Department"
        hint="One department per batch. Its coordinator or faculty administrator approves it."
        error={form.formState.errors.department_id?.message}
      >
        <SelectInput {...form.register("department_id")}>
          <option value="">Choose a department</option>
          {(departments.data?.items ?? []).map((department) => (
            <option key={department.id} value={department.id}>
              {department.name}
            </option>
          ))}
        </SelectInput>
      </Field>
      <Field
        id={labelId}
        label="Batch name"
        error={form.formState.errors.label?.message}
      >
        <input className="input" {...form.register("label")} />
      </Field>
      <Field
        id={manifestId}
        label="Manifest"
        hint="A researchmap-import-v1 JSON file, up to 500 records. Upload each record's file after staging."
        error={
          manifestError ??
          (manifestProblems.length > 0
            ? "See the problems listed above."
            : undefined)
        }
      >
        <input
          className="file-input"
          type="file"
          accept="application/json,.json"
          onChange={(event) => void readManifest(event.target.files?.[0])}
        />
      </Field>
      {manifestRecords !== null ? (
        <p className="muted" role="status">
          Manifest ready: {manifestRecords.toLocaleString("en-GB")}{" "}
          {manifestRecords === 1 ? "record" : "records"}. The server checks it
          when you stage the batch.
        </p>
      ) : null}
      <div className="form-actions">
        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          {mutation.isPending ? "Staging…" : "Stage batch"}
        </Button>
      </div>
    </form>
  );
}

type Source = "spreadsheet" | "manifest";

/** RM-095: the spreadsheet template is the default; a JSON manifest still works. */
function StageBatchPanel({ me }: { me: Me }) {
  const headingId = useId();
  const [source, setSource] = useState<Source>("spreadsheet");
  return (
    <section className="panel" aria-labelledby={headingId}>
      <div className="panel__head">
        <h2 id={headingId}>Stage a batch</h2>
      </div>
      <div className="panel__body form">
        <SegmentedControl<Source>
          label="Stage from"
          value={source}
          options={[
            { value: "spreadsheet", label: "Spreadsheet" },
            { value: "manifest", label: "Manifest (JSON)" },
          ]}
          onValueChange={setSource}
        />
        {source === "spreadsheet" ? (
          <SpreadsheetStageForm me={me} />
        ) : (
          <StageBatchForm me={me} />
        )}
      </div>
    </section>
  );
}

/** Historical import batches the active role administers or may approve (RM-082). */
export function ImportsPage({ me }: { me: Me }) {
  const batches = useBatches();
  const items = batches.data?.items ?? [];
  const administrator = me.active_role?.role_code === "research_administrator";

  return (
    <div className="page imports-page">
      <PageHeader title="Historical import" description={VISIBILITY} />
      {administrator ? <StageBatchPanel me={me} /> : null}
      {batches.isPending ? (
        <Skeleton label="Loading import batches…" rows={3} />
      ) : null}
      {batches.isError ? (
        <ProblemNotice
          variant="page"
          title="Import batches couldn't be loaded"
          error={batches.error}
          fallback="Try again in a moment."
          onRetry={() => void batches.refetch()}
        />
      ) : null}
      {batches.isSuccess && items.length === 0 ? (
        <EmptyState icon="doc" title="No import batches yet">
          <p>
            {administrator
              ? "Stage a batch from the spreadsheet template or a manifest to start."
              : "Batches for your department or faculty appear here when they are staged."}
          </p>
        </EmptyState>
      ) : null}
      {items.length > 0 ? (
        <div className="rows rows--imports">
          <div className="rows__head" aria-hidden="true">
            <span>Batch</span>
            <span>Department</span>
            <span>Records</span>
            <span>State</span>
            <span>Staged</span>
          </div>
          <ul className="rows__list" aria-label="Import batches">
            {items.map((item) => {
              const state = BATCH_STATE[item.state];
              return (
                <li className="rows__row import-row" key={item.id}>
                  <div className="import-row__batch">
                    <Link to={`/imports/${item.id}`}>{item.label}</Link>
                    <span className="muted">
                      by {item.created_by.display_name}
                    </span>
                  </div>
                  <span>{item.department.name}</span>
                  <span className="num">
                    {item.record_count.toLocaleString("en-GB")} records
                  </span>
                  <Badge tone={state.tone}>{state.label}</Badge>
                  <ExactTime value={item.created_at} />
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
