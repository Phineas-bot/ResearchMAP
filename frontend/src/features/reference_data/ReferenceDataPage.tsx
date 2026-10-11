import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { EmptyState, ProblemNotice, Skeleton } from "../../ui/States";
import { Tabs } from "../../ui/Tabs";
import type { Me } from "../identity/api";
import {
  createDepartment,
  createFaculty,
  createPeriod,
  createTerm,
  listDepartments,
  listFaculties,
  listPeriods,
  listTerms,
  referenceKeys,
  type TermKind,
  updateTerm,
  updateUnit,
  type UnitPath,
  type UnitStatus,
} from "./api";
import { useSemesters } from "../semesters/filters";
import { InlineForm } from "./ReferenceForms";
import { PeriodSemesters } from "./Semesters";
import { nameSchema, periodSchema, unitSchema } from "./schemas";

type TabValue = "organization" | TermKind;

function StatusBadge({ active }: { active: boolean }) {
  return (
    <Badge tone={active ? "success" : "neutral"}>
      {active ? "Active" : "Inactive"}
    </Badge>
  );
}

/** Rename and (de)activate actions for one faculty, department or period. */
function UnitActions({
  me,
  path,
  id,
  name,
  status,
}: {
  me: Me;
  path: UnitPath;
  id: string;
  name: string;
  status: UnitStatus;
}) {
  const queryClient = useQueryClient();
  const toggle = useMutation({
    mutationFn: () =>
      updateUnit(me.csrf_token, path, id, {
        status: status === "active" ? "inactive" : "active",
      }),
    onSuccess: () => void queryClient.invalidateQueries(),
  });
  return (
    <div className="reference-row__actions">
      <details className="grant">
        <summary className="grant__summary">
          <Icon name="doc" />
          Rename <span className="visually-hidden">{name}</span>
        </summary>
        <InlineForm
          label={`Rename ${name}`}
          action="renaming"
          submitLabel="Save name"
          schema={nameSchema(200)}
          defaults={{ name }}
          fields={[{ name: "name", label: "Name" }]}
          submit={(values) =>
            updateUnit(me.csrf_token, path, id, { name: values.name })
          }
        />
      </details>
      <Button
        variant={status === "active" ? "danger" : "secondary"}
        size="sm"
        disabled={toggle.isPending}
        onClick={() => toggle.mutate()}
      >
        {status === "active" ? "Deactivate" : "Reactivate"}{" "}
        <span className="visually-hidden">{name}</span>
      </Button>
      <ProblemNotice
        error={toggle.error}
        fallback="The change could not be saved."
      />
    </div>
  );
}

function OrganizationTab({ me }: { me: Me }) {
  const faculties = useQuery({
    queryKey: referenceKeys.faculties,
    queryFn: ({ signal }) => listFaculties(signal),
  });
  const departments = useQuery({
    queryKey: referenceKeys.departments,
    queryFn: ({ signal }) => listDepartments(signal),
  });
  const periods = useQuery({
    queryKey: referenceKeys.periods,
    queryFn: ({ signal }) => listPeriods(signal),
  });
  const semesters = useSemesters();

  if (
    faculties.isPending ||
    departments.isPending ||
    periods.isPending ||
    semesters.isPending
  ) {
    return <Skeleton label="Loading the organization…" rows={4} />;
  }
  if (
    faculties.isError ||
    departments.isError ||
    periods.isError ||
    semesters.isError
  ) {
    return (
      <ProblemNotice
        variant="page"
        title="The organization couldn't be loaded"
        error={
          faculties.error ??
          departments.error ??
          periods.error ??
          semesters.error
        }
        fallback="Try again in a moment."
        onRetry={() => {
          void faculties.refetch();
          void departments.refetch();
          void periods.refetch();
          void semesters.refetch();
        }}
      />
    );
  }

  return (
    <div className="reference-tab">
      {faculties.data.length === 0 ? (
        <EmptyState icon="building" title="No faculties yet">
          <p>Add the first faculty with the form below.</p>
        </EmptyState>
      ) : null}
      {faculties.data.map((faculty) => {
        const own = departments.data.filter(
          (department) => department.faculty_id === faculty.id,
        );
        return (
          <section key={faculty.id} className="panel" aria-label={faculty.name}>
            <div className="panel__head reference-row">
              <div className="reference-row__who">
                <h2 className="panel__title">{faculty.name}</h2>
                <span className="mono muted">{faculty.code}</span>
              </div>
              <StatusBadge active={faculty.status === "active"} />
              <UnitActions
                me={me}
                path="faculties"
                id={faculty.id}
                name={faculty.name}
                status={faculty.status as UnitStatus}
              />
            </div>
            <div className="panel__body">
              <ul
                className="rows__list reference-rows"
                aria-label={`Departments of ${faculty.name}`}
              >
                {own.length === 0 ? (
                  <li className="muted">No departments yet.</li>
                ) : null}
                {own.map((department) => (
                  <li key={department.id} className="rows__row reference-row">
                    <div className="reference-row__who">
                      <span>{department.name}</span>
                      <span className="mono muted">{department.code}</span>
                    </div>
                    <StatusBadge active={department.status === "active"} />
                    <UnitActions
                      me={me}
                      path="departments"
                      id={department.id}
                      name={department.name}
                      status={department.status as UnitStatus}
                    />
                  </li>
                ))}
              </ul>
              {faculty.status === "active" ? (
                <details className="grant">
                  <summary className="grant__summary">
                    <Icon name="plus" />
                    Add a department
                  </summary>
                  <InlineForm
                    label={`Add a department to ${faculty.name}`}
                    action="adding the department"
                    submitLabel="Add department"
                    schema={unitSchema}
                    defaults={{ code: "", name: "" }}
                    fields={[
                      {
                        name: "code",
                        label: "Code",
                        hint: "A short code such as CS. It can't be changed later.",
                      },
                      { name: "name", label: "Name" },
                    ]}
                    submit={(values) =>
                      createDepartment(me.csrf_token, {
                        ...values,
                        faculty_id: faculty.id,
                      })
                    }
                  />
                </details>
              ) : null}
            </div>
          </section>
        );
      })}
      <section className="panel" aria-label="Add a faculty">
        <div className="panel__head">
          <h2 className="panel__title">Add a faculty</h2>
        </div>
        <div className="panel__body">
          <InlineForm
            label="Add a faculty"
            action="adding the faculty"
            submitLabel="Add faculty"
            schema={unitSchema}
            defaults={{ code: "", name: "" }}
            fields={[
              {
                name: "code",
                label: "Code",
                hint: "A short code such as SCI. It can't be changed later.",
              },
              { name: "name", label: "Name" },
            ]}
            submit={(values) => createFaculty(me.csrf_token, values)}
          />
        </div>
      </section>
      <section className="panel" aria-label="Academic periods">
        <div className="panel__head">
          <h2 className="panel__title">Academic periods</h2>
        </div>
        <div className="panel__body">
          <ul
            className="rows__list reference-rows"
            aria-label="Academic periods"
          >
            {periods.data.map((period) => (
              <li key={period.id} className="rows__row reference-period">
                <div className="reference-row">
                  <div className="reference-row__who">
                    <span>{period.name}</span>
                    <span className="mono muted">
                      {period.code} · {period.starts_on} to {period.ends_on}
                    </span>
                  </div>
                  <StatusBadge active={period.status === "active"} />
                  <UnitActions
                    me={me}
                    path="academic-periods"
                    id={period.id}
                    name={period.name}
                    status={period.status}
                  />
                </div>
                <PeriodSemesters
                  me={me}
                  period={period}
                  semesters={semesters.data.items.filter(
                    (semester) => semester.academic_period_id === period.id,
                  )}
                />
              </li>
            ))}
          </ul>
          <details className="grant">
            <summary className="grant__summary">
              <Icon name="plus" />
              Add an academic period
            </summary>
            <InlineForm
              label="Add an academic period"
              action="adding the academic period"
              submitLabel="Add period"
              schema={periodSchema}
              defaults={{ code: "", name: "", starts_on: "", ends_on: "" }}
              fields={[
                { name: "code", label: "Code", hint: "For example 2027-28." },
                { name: "name", label: "Name" },
                { name: "starts_on", label: "First day", type: "date" },
                { name: "ends_on", label: "Last day", type: "date" },
              ]}
              submit={(values) => createPeriod(me.csrf_token, values)}
            />
          </details>
        </div>
      </section>
    </div>
  );
}

const TERM_LABELS: Record<TermKind, { one: string; many: string }> = {
  "research-areas": { one: "research area", many: "Research areas" },
  technologies: { one: "technology", many: "Technologies" },
};

function TermsTab({ me, kind }: { me: Me; kind: TermKind }) {
  const queryClient = useQueryClient();
  const labels = TERM_LABELS[kind];
  const terms = useQuery({
    queryKey: referenceKeys.terms(kind),
    queryFn: ({ signal }) => listTerms(kind, signal),
  });
  const toggle = useMutation({
    mutationFn: (term: { id: string; active: boolean }) =>
      updateTerm(me.csrf_token, kind, term.id, { active: !term.active }),
    onSuccess: () => void queryClient.invalidateQueries(),
  });

  return (
    <div className="reference-tab">
      <section className="panel" aria-label={`Add a ${labels.one}`}>
        <div className="panel__head">
          <h2 className="panel__title">Add a {labels.one}</h2>
        </div>
        <div className="panel__body">
          <InlineForm
            label={`Add a ${labels.one}`}
            action={`adding the ${labels.one}`}
            submitLabel={`Add ${labels.one}`}
            schema={nameSchema()}
            defaults={{ name: "" }}
            fields={[
              {
                name: "name",
                label: "Name",
                hint: "Its code is made from the name and never changes.",
              },
            ]}
            submit={(values) => createTerm(me.csrf_token, kind, values.name)}
          />
        </div>
      </section>
      {terms.isPending ? (
        <Skeleton label={`Loading ${labels.many.toLowerCase()}…`} rows={4} />
      ) : terms.isError ? (
        <ProblemNotice
          variant="page"
          title={`${labels.many} couldn't be loaded`}
          error={terms.error}
          fallback="Try again in a moment."
          onRetry={() => void terms.refetch()}
        />
      ) : terms.data.items.length === 0 ? (
        <EmptyState icon="info" title={`No ${labels.many.toLowerCase()} yet`}>
          <p>Add the first one with the form above.</p>
        </EmptyState>
      ) : (
        <div className="rows rows--terms">
          <div className="rows__head" aria-hidden="true">
            <span>Name</span>
            <span>Used by</span>
            <span>Status</span>
            <span />
          </div>
          <ul className="rows__list" aria-label={labels.many}>
            {terms.data.items.map((term) => (
              <li key={term.id} className="rows__row reference-row">
                <div className="reference-row__who">
                  <span>{term.name}</span>
                  <span className="mono muted">{term.code}</span>
                </div>
                <span className="num">
                  {term.verified_works === 1
                    ? "1 work"
                    : `${term.verified_works} works`}
                </span>
                <StatusBadge active={term.active} />
                <div className="reference-row__actions">
                  <details className="grant">
                    <summary className="grant__summary">
                      <Icon name="doc" />
                      Rename{" "}
                      <span className="visually-hidden">{term.name}</span>
                    </summary>
                    <InlineForm
                      label={`Rename ${term.name}`}
                      action="renaming"
                      submitLabel="Save name"
                      schema={nameSchema()}
                      defaults={{ name: term.name }}
                      fields={[{ name: "name", label: "Name" }]}
                      submit={(values) =>
                        updateTerm(me.csrf_token, kind, term.id, {
                          name: values.name,
                        })
                      }
                    />
                  </details>
                  <Button
                    variant={term.active ? "danger" : "secondary"}
                    size="sm"
                    disabled={toggle.isPending}
                    onClick={() => toggle.mutate(term)}
                  >
                    {term.active ? "Deactivate" : "Reactivate"}{" "}
                    <span className="visually-hidden">{term.name}</span>
                  </Button>
                </div>
              </li>
            ))}
          </ul>
          <ProblemNotice
            error={toggle.error}
            fallback="The change could not be saved."
          />
        </div>
      )}
    </div>
  );
}

/** Faculties, departments, periods and taxonomies for Research Administrators (RM-095). */
export function ReferenceDataPage({ me }: { me: Me }) {
  const [tab, setTab] = useState<TabValue>("organization");
  return (
    <div className="page">
      <PageHeader
        title="Reference data"
        description="Faculties, departments, academic periods, research areas and technologies. Nothing is deleted: a deactivated entry stays on existing records but can't be newly chosen. Every change is written to the audit log."
      />
      <Tabs<TabValue>
        label="Reference data"
        value={tab}
        onValueChange={setTab}
        items={[
          {
            value: "organization",
            label: "Organization",
            content: <OrganizationTab me={me} />,
          },
          {
            value: "research-areas",
            label: "Research areas",
            content: <TermsTab me={me} kind="research-areas" />,
          },
          {
            value: "technologies",
            label: "Technologies",
            content: <TermsTab me={me} kind="technologies" />,
          },
        ]}
      />
    </div>
  );
}
