import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field, SelectInput } from "../../ui/Field";
import { summaryItems, type FormField } from "../../ui/forms";
import { PageHeader } from "../../ui/PageHeader";
import { EmptyState, ProblemNotice, Skeleton } from "../../ui/States";
import { ExactTime } from "../../ui/When";
import type { Me } from "../identity/api";
import { roleLabel } from "../proposals/roles";
import { auditKeys, searchAudit, type AuditFilters } from "./api";

// Every role an audit record can name, including the retired reviewer role.
const ACTOR_ROLES = [
  "researcher",
  "supervisor",
  "reviewer",
  "department_coordinator",
  "faculty_administrator",
  "research_administrator",
  "system_administrator",
] as const;

const schema = z.object({
  action: z.string().trim().max(100, "Use 100 characters or fewer."),
  actor_role: z
    .string()
    .refine(
      (value) =>
        value === "" || (ACTOR_ROLES as readonly string[]).includes(value),
      { message: "Choose a role from the list." },
    ),
  actor_name: z.string().trim().max(200, "Use 200 characters or fewer."),
});

const EMPTY: AuditFilters = { action: "", actor_role: "", actor_name: "" };
const FIELDS = [
  { name: "action", id: "audit-action", label: "Action" },
  { name: "actor_role", id: "audit-actor-role", label: "Actor role" },
  { name: "actor_name", id: "audit-actor-name", label: "Actor name" },
] as const satisfies readonly FormField<AuditFilters>[];

// RM-102: each institution administrator sees one part of the audit.
const DESCRIPTIONS: Record<string, string> = {
  system_administrator:
    "Search the permanent record of account, organization and agent activity.",
  research_administrator:
    "Search the permanent record of research and governance activity across the institution. Account, organization and agent activity is for the System Administrator.",
};

export function AuditPage({ me }: { me: Me }) {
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
        description={
          DESCRIPTIONS[me.active_role?.role_code ?? ""] ??
          "Only research and system administrators can search the audit."
        }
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
            id="audit-actor-role"
            label="Actor role"
            error={form.formState.errors.actor_role?.message}
          >
            <SelectInput {...form.register("actor_role")}>
              <option value="">Any role</option>
              {ACTOR_ROLES.map((code) => (
                <option key={code} value={code}>
                  {roleLabel(code)}
                </option>
              ))}
            </SelectInput>
          </Field>
          <Field
            id="audit-actor-name"
            label="Actor name"
            hint="Part of a person's name."
            error={form.formState.errors.actor_name?.message}
          >
            <input className="input" {...form.register("actor_name")} />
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
          <p>Try fewer or broader filters.</p>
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
