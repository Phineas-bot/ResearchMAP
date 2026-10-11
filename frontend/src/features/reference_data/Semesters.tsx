import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId } from "react";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { Icon } from "../../ui/Icon";
import { ProblemNotice } from "../../ui/States";
import type { Me } from "../identity/api";
import {
  createSemester,
  type Semester,
  SEMESTER_TERMS,
  type SemesterTerm,
  updateSemester,
} from "../semesters/api";
import type { AcademicPeriod } from "./api";
import { InlineForm } from "./ReferenceForms";
import { semesterDatesSchema, semesterSchema } from "./schemas";

const TERMS = Object.entries(SEMESTER_TERMS).map(([value, label]) => ({
  value,
  label,
}));

/** Change a semester's dates, or (de)activate it. Its term and year never change. */
function SemesterActions({ me, semester }: { me: Me; semester: Semester }) {
  const queryClient = useQueryClient();
  const toggle = useMutation({
    mutationFn: () =>
      updateSemester(me.csrf_token, semester.id, {
        status: semester.status === "active" ? "inactive" : "active",
      }),
    onSuccess: () => void queryClient.invalidateQueries(),
  });
  return (
    <div className="reference-row__actions">
      <details className="grant">
        <summary className="grant__summary">
          <Icon name="doc" />
          Edit <span className="visually-hidden">{semester.name}</span>
        </summary>
        <InlineForm
          label={`Change the dates of ${semester.name}`}
          action="changing the dates"
          submitLabel="Save dates"
          schema={semesterDatesSchema}
          defaults={{
            starts_on: semester.starts_on,
            ends_on: semester.ends_on,
          }}
          fields={[
            { name: "starts_on", label: "First day", type: "date" },
            { name: "ends_on", label: "Last day", type: "date" },
          ]}
          submit={(values) =>
            updateSemester(me.csrf_token, semester.id, values)
          }
        />
        <div>
          <Button
            variant={semester.status === "active" ? "danger" : "secondary"}
            size="sm"
            disabled={toggle.isPending}
            onClick={() => toggle.mutate()}
          >
            {semester.status === "active" ? "Deactivate" : "Reactivate"}{" "}
            <span className="visually-hidden">{semester.name}</span>
          </Button>
        </div>
        <ProblemNotice
          error={toggle.error}
          fallback="The change could not be saved."
        />
      </details>
    </div>
  );
}

/**
 * The semesters inside one academic year (RM-105). Proposals choose from active
 * semesters that haven't ended; a deactivated one stays on the records that have it.
 */
export function PeriodSemesters({
  me,
  period,
  semesters,
}: {
  me: Me;
  period: AcademicPeriod;
  semesters: readonly Semester[];
}) {
  const titleId = useId();
  const taken = new Set(semesters.map((semester) => semester.term));
  const free = TERMS.filter((term) => !taken.has(term.value as SemesterTerm));
  return (
    <div className="reference-semesters">
      <h3 id={titleId} className="reference-semesters__title">
        Semesters of {period.code}
      </h3>
      {semesters.length === 0 ? (
        <p className="muted">
          No semesters yet. Researchers can choose this academic year for a
          proposal once it has one.
        </p>
      ) : (
        <ul
          className="rows__list reference-rows"
          aria-label={`Semesters of ${period.code}`}
        >
          {[...semesters]
            .sort((a, b) => a.starts_on.localeCompare(b.starts_on))
            .map((semester) => (
              <li key={semester.id} className="rows__row reference-row">
                <div className="reference-row__who">
                  <span>{semester.name}</span>
                  <span className="mono muted">
                    {semester.starts_on} to {semester.ends_on}
                  </span>
                </div>
                <Badge
                  tone={semester.status === "active" ? "success" : "neutral"}
                >
                  {semester.status === "active" ? "Active" : "Inactive"}
                </Badge>
                <SemesterActions me={me} semester={semester} />
              </li>
            ))}
        </ul>
      )}
      {period.status === "active" && free.length > 0 ? (
        <details className="grant">
          <summary className="grant__summary">
            <Icon name="plus" />
            Add a semester
          </summary>
          <InlineForm
            label={`Add a semester to ${period.code}`}
            action="adding the semester"
            submitLabel="Add semester"
            schema={semesterSchema}
            defaults={{
              term: (free[0]?.value ?? "FALL") as SemesterTerm,
              starts_on: "",
              ends_on: "",
            }}
            fields={[
              {
                name: "term",
                label: "Semester",
                options: free,
                hint: `Its dates must fall within ${period.starts_on} to ${period.ends_on} and not overlap another semester.`,
              },
              { name: "starts_on", label: "First day", type: "date" },
              { name: "ends_on", label: "Last day", type: "date" },
            ]}
            submit={(values) =>
              createSemester(me.csrf_token, {
                ...values,
                academic_period_id: period.id,
              })
            }
          />
        </details>
      ) : null}
    </div>
  );
}
