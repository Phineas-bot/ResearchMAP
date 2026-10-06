import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field } from "../../ui/Field";
import { summaryItems, type FormField } from "../../ui/forms";
import { PageHeader } from "../../ui/PageHeader";
import { EmptyState, ProblemNotice, Skeleton } from "../../ui/States";
import { ExactTime } from "../../ui/When";
import { auditKeys, searchAudit, type AuditFilters } from "./api";

const schema = z.object({
  action: z.string().trim().max(100, "Use 100 characters or fewer."),
  target_id: z
    .string()
    .trim()
    .refine((value) => value === "" || z.uuid().safeParse(value).success, {
      message: "Enter a UUID or leave this blank.",
    }),
  correlation_id: z.string().trim().max(64, "Use 64 characters or fewer."),
});

const EMPTY: AuditFilters = { action: "", target_id: "", correlation_id: "" };
const FIELDS = [
  { name: "action", id: "audit-action", label: "Action" },
  { name: "target_id", id: "audit-target", label: "Target ID" },
  { name: "correlation_id", id: "audit-correlation", label: "Correlation ID" },
] as const satisfies readonly FormField<AuditFilters>[];

export function AuditPage() {
  const [filters, setFilters] = useState<AuditFilters>(EMPTY);
  const [focusKey, setFocusKey] = useState(0);
  const form = useForm<AuditFilters>({
    resolver: zodResolver(schema),
    defaultValues: EMPTY,
    shouldFocusError: false,
  });
  const records = useQuery({
    queryKey: auditKeys.search(filters),
    queryFn: ({ signal }) => searchAudit(filters, signal),
  });
  const errors = summaryItems(form.formState.errors, FIELDS);

  return (
    <div className="page audit-page">
      <PageHeader
        title="Governance audit"
        description="Search immutable evidence available to your current governance role and scope."
      />
      <form
        className="panel audit-search"
        aria-label="Search audit"
        noValidate
        onSubmit={form.handleSubmit(
          (values) => setFilters(values),
          () => setFocusKey((value) => value + 1),
        )}
      >
        <div className="panel__head">
          <h2 className="panel__title">Search</h2>
        </div>
        <div className="panel__body audit-search__fields">
          <ErrorSummary action="searching" items={errors} focusKey={focusKey} />
          <Field
            id="audit-action"
            label="Action"
            error={form.formState.errors.action?.message}
          >
            <input className="input" {...form.register("action")} />
          </Field>
          <Field
            id="audit-target"
            label="Target ID"
            error={form.formState.errors.target_id?.message}
          >
            <input className="input mono" {...form.register("target_id")} />
          </Field>
          <Field
            id="audit-correlation"
            label="Correlation ID"
            error={form.formState.errors.correlation_id?.message}
          >
            <input
              className="input mono"
              {...form.register("correlation_id")}
            />
          </Field>
          <div className="form-actions">
            <Button type="submit" variant="primary">
              Search audit
            </Button>
            <Button
              onClick={() => {
                form.reset(EMPTY);
                setFilters(EMPTY);
              }}
            >
              Clear
            </Button>
          </div>
        </div>
      </form>
      {records.isPending ? (
        <Skeleton label="Loading audit records…" rows={5} />
      ) : records.isError ? (
        <ProblemNotice
          error={records.error}
          fallback="Audit records couldn't be loaded."
          onRetry={() => void records.refetch()}
        />
      ) : records.data.items.length === 0 ? (
        <EmptyState icon="search" title="No audit records found">
          <p>
            Try broader search terms within your authorized governance scope.
          </p>
        </EmptyState>
      ) : (
        <div className="rows audit-rows">
          <div className="rows__head" aria-hidden="true">
            <span>Action and target</span>
            <span>Actor</span>
            <span>Time</span>
            <span>Result</span>
            <span>Correlation</span>
          </div>
          <ul className="rows__list" aria-label="Audit records">
            {records.data.items.map((record) => (
              <li key={record.id} className="rows__row audit-row">
                <div>
                  <strong>{record.action}</strong>
                  <p className="muted">
                    {record.target.type}{" "}
                    {record.target.id ? (
                      <span className="mono">{record.target.id}</span>
                    ) : (
                      "—"
                    )}
                  </p>
                </div>
                <div>
                  <strong>
                    {record.actor.display_name ?? "System worker"}
                  </strong>
                  <p className="muted">{record.actor.role ?? "system"}</p>
                  {record.via_agent ? (
                    <Badge tone="info">Via agent</Badge>
                  ) : null}
                </div>
                <ExactTime value={record.occurred_at} />
                <div>
                  <Badge tone="neutral">{record.result}</Badge>
                </div>
                <span className="mono audit-row__correlation">
                  {record.correlation_id ?? "unavailable"}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
