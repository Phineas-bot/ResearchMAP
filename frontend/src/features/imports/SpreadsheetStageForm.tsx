import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router-dom";
import { z } from "zod";

import { Button } from "../../ui/Button";
import { ErrorSummary, type SummaryItem } from "../../ui/ErrorSummary";
import { Field, SelectInput } from "../../ui/Field";
import {
  formLevelError,
  serverFieldErrorPaths,
  summaryItems,
} from "../../ui/forms";
import { ProblemNotice } from "../../ui/States";
import type { Me } from "../identity/api";
import { importKeys, stageBatch, uploadRecordFile } from "./api";
import { useDepartments } from "./queries";
import {
  convertRows,
  parseCsv,
  readCsvText,
  rowOfManifestField,
  type RowProblem,
  sha256Hex,
  TEMPLATE_COLUMNS,
  TEMPLATE_HREF,
} from "./spreadsheet";

const schema = z.object({
  department_id: z.string().min(1, "Choose the batch's department."),
  label: z
    .string()
    .trim()
    .min(3, "Name the batch in at least 3 characters.")
    .max(200, "Keep the name to 200 characters or fewer."),
});
type Values = z.infer<typeof schema>;

/**
 * Stage a batch from the spreadsheet template and its record files (RM-095). Rows are
 * checked here, then the batch is staged and each record's file uploaded, so there is
 * no manifest to write and no file to upload one by one.
 */
export function SpreadsheetStageForm({ me }: { me: Me }) {
  const departmentId = useId();
  const labelId = useId();
  const sheetId = useId();
  const filesId = useId();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const departments = useDepartments();
  const attempt = useRef<string | null>(null);
  const [focusKey, setFocusKey] = useState(0);
  const [sheet, setSheet] = useState<File | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [problems, setProblems] = useState<SummaryItem[]>([]);
  const [failure, setFailure] = useState<unknown>(null);
  const [progress, setProgress] = useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    shouldFocusError: false,
    defaultValues: { department_id: "", label: "" },
  });
  const fields = [
    { name: "department_id" as const, id: departmentId, label: "Department" },
    { name: "label" as const, id: labelId, label: "Batch name" },
  ];

  const rowItems = (rows: RowProblem[]): SummaryItem[] =>
    rows.map((item) => ({
      fieldId: sheetId,
      label: `Row ${item.row}`,
      message: item.message,
    }));

  async function stage(values: Values) {
    setFailure(null);
    const missing: SummaryItem[] = [];
    if (!sheet) {
      missing.push({
        fieldId: sheetId,
        label: "Spreadsheet",
        message: "Choose the filled-in spreadsheet.",
      });
    }
    if (files.length === 0) {
      missing.push({
        fieldId: filesId,
        label: "Record files",
        message: "Choose the record files.",
      });
    }
    if (missing.length > 0 || !sheet) {
      setProblems(missing);
      setFocusKey((value) => value + 1);
      return;
    }
    try {
      setProgress(
        `Checking ${files.length} ${files.length === 1 ? "file" : "files"}…`,
      );
      const checksums = new Map<string, string>();
      for (const file of files) checksums.set(file.name, await sha256Hex(file));
      const { manifest, problems: rows } = convertRows(
        parseCsv(await readCsvText(sheet)),
        checksums,
      );
      if (!manifest) {
        setProblems(rowItems(rows));
        setFocusKey((value) => value + 1);
        return;
      }
      setProblems([]);
      setProgress("Staging the batch…");
      attempt.current ??= crypto.randomUUID();
      const batch = await stageBatch(me.csrf_token, attempt.current, {
        department_id: values.department_id,
        label: values.label.trim(),
        manifest,
      });
      attempt.current = null;
      const byName = new Map(files.map((file) => [file.name, file]));
      const uploads = batch.records.filter((record) =>
        byName.has(record.file.filename),
      );
      for (const [index, record] of uploads.entries()) {
        setProgress(`Uploading ${index + 1} of ${uploads.length} files…`);
        // A failed upload stays visible on the batch page, which offers it again.
        await uploadRecordFile(
          me.csrf_token,
          record.id,
          byName.get(record.file.filename) as File,
        ).catch(() => undefined);
      }
      void queryClient.invalidateQueries({ queryKey: importKeys.all });
      void navigate(`/imports/${batch.id}`);
    } catch (error) {
      // Every server field error is listed: by row when it names a record, else
      // beside the form field it names, else against the spreadsheet.
      const items = serverFieldErrorPaths(error).map(
        ({ field, message }): SummaryItem => {
          const row = rowOfManifestField(field);
          if (row !== null) return rowItems([{ row, message }])[0];
          const match = fields.find(({ name }) => name === field);
          return match
            ? { fieldId: match.id, label: match.label, message }
            : { fieldId: sheetId, label: "Spreadsheet", message };
        },
      );
      setProblems(items);
      setFailure(error);
      setFocusKey((value) => value + 1);
    } finally {
      setProgress(null);
    }
  }

  // Through a mutation, so the idempotency ref is only read when staging runs.
  const staging = useMutation({ mutationFn: stage });
  const busy = progress !== null;

  return (
    <form
      className="form"
      noValidate
      aria-label="Stage from a spreadsheet"
      onSubmit={form.handleSubmit(
        (values) => staging.mutate(values),
        () => setFocusKey((value) => value + 1),
      )}
    >
      <ErrorSummary
        action="staging the batch"
        items={[...summaryItems(form.formState.errors, fields), ...problems]}
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(failure)}
        fallback="The batch couldn't be staged. Nothing was recorded."
      />
      <p className="muted">
        <a href={TEMPLATE_HREF} download="researchmap-import-template.csv">
          Download the spreadsheet template
        </a>{" "}
        (CSV, opens in Excel). Fill in one row per record, save it as CSV, then
        choose it here with the record files.
      </p>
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
        id={sheetId}
        label="Spreadsheet"
        hint={`A CSV file with the template's columns: ${TEMPLATE_COLUMNS.join(", ")}. Separate several keywords, co-researchers or areas with ";", and write co-researchers as Name <email>.`}
        error={
          problems.some((item) => item.fieldId === sheetId)
            ? "See the problems listed above."
            : undefined
        }
      >
        <input
          className="file-input"
          type="file"
          accept=".csv,text/csv"
          onChange={(event) => {
            attempt.current = null;
            setSheet(event.target.files?.[0] ?? null);
          }}
        />
      </Field>
      <Field
        id={filesId}
        label="Record files"
        hint="The PDF or Word file named in each row's file_name column. They are checked against the spreadsheet and uploaded after staging."
        error={
          problems.some((item) => item.fieldId === filesId)
            ? "Choose the record files."
            : undefined
        }
      >
        <input
          className="file-input"
          type="file"
          multiple
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          onChange={(event) => {
            attempt.current = null;
            setFiles([...(event.target.files ?? [])]);
          }}
        />
      </Field>
      {progress ? (
        <p className="muted" role="status">
          {progress}
        </p>
      ) : null}
      <div className="form-actions">
        <Button type="submit" variant="primary" disabled={busy}>
          {busy ? "Working…" : "Stage batch"}
        </Button>
      </div>
    </form>
  );
}
