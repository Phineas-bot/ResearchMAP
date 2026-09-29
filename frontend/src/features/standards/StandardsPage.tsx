import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { PageHeader } from "../../ui/PageHeader";
import { EmptyState, ProblemNotice, Skeleton } from "../../ui/States";
import type { Me } from "../identity/api";
import {
  activateStandard,
  createNextVersion,
  createStandard,
  getStandards,
  standardKeys,
  type ResearchType,
  validateStandard,
} from "./api";

const schema = z.object({
  researchType: z.enum(["BSC_PROJECT", "MASTERS_THESIS", "FACULTY_RESEARCH"]),
  requirementCode: z
    .string()
    .regex(/^[A-Z0-9_]+$/)
    .max(40),
  sectionTitle: z.string().min(1).max(200),
});
type Values = z.infer<typeof schema>;

export function StandardsPage({ me }: { me: Me }) {
  const facultyId = me.active_role?.scope.faculty?.id;
  const client = useQueryClient();
  const query = useQuery({
    queryKey: standardKeys.list(facultyId ?? "none"),
    queryFn: ({ signal }) => getStandards(facultyId!, signal),
    enabled: Boolean(facultyId),
    retry: false,
  });
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      researchType: "BSC_PROJECT",
      requirementCode: "FINAL_REPORT",
      sectionTitle: "Introduction",
    },
  });
  const refresh = async () =>
    client.invalidateQueries({ queryKey: standardKeys.list(facultyId!) });
  const create = useMutation({
    mutationFn: (v: Values) =>
      createStandard(me.csrf_token, {
        faculty_id: facultyId!,
        research_type: v.researchType as ResearchType,
        submission_requirement_code: v.requirementCode,
        rules_schema_version: 1,
        rules: [
          {
            id: "required-introduction",
            type: "REQUIRED_SECTION",
            severity: "WARNING",
            title: `Includes ${v.sectionTitle}`,
            section_title: v.sectionTitle,
          },
        ],
      }),
    onSuccess: refresh,
  });
  if (!facultyId)
    return (
      <div className="page">
        <PageHeader title="Faculty standards" />
        <EmptyState title="No faculty scope">
          <p>Switch to a faculty administrator role to manage standards.</p>
        </EmptyState>
      </div>
    );
  return (
    <div className="page standards-page">
      <PageHeader
        title="Faculty standards"
        description="Versioned, evidence-based checks for an exact research type and submission requirement."
      />
      <section className="panel panel__body" aria-labelledby="new-standard">
        <h2 id="new-standard">Create a standard</h2>
        <form
          className="form-grid"
          onSubmit={form.handleSubmit((v) => create.mutate(v))}
        >
          <label>
            Research type
            <select {...form.register("researchType")}>
              <option value="BSC_PROJECT">BSc project</option>
              <option value="MASTERS_THESIS">Master's thesis</option>
              <option value="FACULTY_RESEARCH">Faculty research</option>
            </select>
          </label>
          <label>
            Requirement code
            <input {...form.register("requirementCode")} />
          </label>
          <label>
            Required section
            <input {...form.register("sectionTitle")} />
          </label>
          <Button type="submit" variant="primary" disabled={create.isPending}>
            Create draft
          </Button>
        </form>
        {create.isError ? (
          <ProblemNotice
            error={create.error}
            fallback="The standard could not be created."
          />
        ) : null}
      </section>
      {query.isPending ? (
        <Skeleton label="Loading faculty standards…" />
      ) : query.isError ? (
        <ProblemNotice
          error={query.error}
          fallback="The standards could not be loaded."
          onRetry={() => void query.refetch()}
        />
      ) : query.data.items.length === 0 ? (
        <EmptyState title="No standards yet">
          <p>Create the first exact-scope draft above.</p>
        </EmptyState>
      ) : (
        <section aria-label="Standard versions" className="standards-list">
          {query.data.items.map((item) => (
            <StandardCard key={item.id} item={item} me={me} refresh={refresh} />
          ))}
        </section>
      )}
    </div>
  );
}

function StandardCard({
  item,
  me,
  refresh,
}: {
  item: Awaited<ReturnType<typeof getStandards>>["items"][number];
  me: Me;
  refresh: () => Promise<unknown>;
}) {
  const validate = useMutation({
    mutationFn: () => validateStandard(me.csrf_token, item.id),
    onSuccess: refresh,
  });
  const next = useMutation({
    mutationFn: () => createNextVersion(me.csrf_token, item.profile_id),
    onSuccess: refresh,
  });
  const activation = useForm<{ effectiveAt: string; rationale: string }>({
    defaultValues: { effectiveAt: "", rationale: "" },
  });
  const activate = useMutation({
    mutationFn: (v: { effectiveAt: string; rationale: string }) =>
      activateStandard(
        me.csrf_token,
        item.id,
        new Date(v.effectiveAt).toISOString(),
        v.rationale,
      ),
    onSuccess: refresh,
  });
  return (
    <article className="panel panel__body standard-card">
      <header>
        <div>
          <span className="eyebrow">
            {item.scope.research_type} ·{" "}
            <span className="mono">
              {item.scope.submission_requirement_code}
            </span>
          </span>
          <h2>Version {item.version}</h2>
        </div>
        <Badge tone={item.status === "DRAFT" ? "attention" : "success"}>
          {item.status}
        </Badge>
      </header>
      <ol>
        {item.rules.map((rule) => (
          <li key={rule.id}>
            <strong>{rule.title}</strong>{" "}
            <span className="muted">
              {rule.type.replaceAll("_", " ")} · {rule.severity}
            </span>
          </li>
        ))}
      </ol>
      {item.status === "DRAFT" ? (
        <Button
          variant="primary"
          onClick={() => validate.mutate()}
          disabled={validate.isPending}
        >
          Validate and freeze
        </Button>
      ) : (
        <>
          <form
            className="form-grid"
            onSubmit={activation.handleSubmit((v) => activate.mutate(v))}
          >
            <label>
              Effective UTC time
              <input
                type="datetime-local"
                required
                {...activation.register("effectiveAt")}
              />
            </label>
            <label>
              Rationale
              <textarea
                minLength={10}
                maxLength={2000}
                required
                {...activation.register("rationale")}
              />
            </label>
            <Button type="submit" disabled={activate.isPending}>
              Activate
            </Button>
          </form>
          <Button
            variant="ghost"
            onClick={() => next.mutate()}
            disabled={next.isPending}
          >
            Create next draft
          </Button>
        </>
      )}
      {validate.isError || activate.isError || next.isError ? (
        <ProblemNotice
          error={validate.error ?? activate.error ?? next.error}
          fallback="The standard action could not be completed."
        />
      ) : null}
    </article>
  );
}
