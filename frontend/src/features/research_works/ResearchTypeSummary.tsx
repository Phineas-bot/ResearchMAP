import { useId, useState } from "react";
import { Link } from "react-router-dom";

import { SelectInput } from "../../ui/Field";
import { ProblemNotice, Skeleton } from "../../ui/States";
import type { ResearchType } from "../proposals/api";
import { semesterLabel } from "../semesters/api";
import { useSemesters } from "../semesters/filters";
import { useSummary } from "./queries";

const TYPES: { value: ResearchType; label: string }[] = [
  { value: "BSC_PROJECT", label: "BSc projects" },
  { value: "MASTERS_THESIS", label: "Master's theses" },
  { value: "FACULTY_RESEARCH", label: "Faculty research" },
];

/**
 * The staff dashboard's counts for each research type in one semester (RM-105). Each
 * count opens the portfolio view behind it, filtered the same way, and equals its total.
 */
export function ResearchTypeSummary() {
  const titleId = useId();
  const semesterId = useId();
  const semesters = useSemesters();
  // Undefined until someone chooses: the semester containing today, else the next.
  const [chosen, setChosen] = useState<string>();
  const preselected =
    semesters.data?.items.find((semester) => semester.default)?.id ?? "";
  const semester = chosen ?? preselected;
  const summary = useSummary(
    { researchType: null, semester: semester || null },
    !semesters.isPending,
  );

  if (semesters.isPending || summary.isPending) {
    return <Skeleton label="Loading counts by research type…" rows={2} />;
  }
  if (summary.isError) {
    return (
      <ProblemNotice
        error={summary.error}
        title="Counts by research type couldn't be loaded"
        fallback="Try again in a moment."
        onRetry={() => void summary.refetch()}
      />
    );
  }
  const views = summary.data;
  if (views.length === 0) return null;

  const linkTo = (view: string, type: ResearchType) => {
    const query = new URLSearchParams([
      ["view", view],
      ["type", type],
    ]);
    if (semester) query.set("semester", semester);
    return `/research?${query}`;
  };

  return (
    <section className="section" aria-labelledby={titleId}>
      <div className="section__head section__head--wrap">
        <h2 id={titleId} className="section__title">
          By research type
        </h2>
        <div className="inline-field">
          <label className="inline-field__label" htmlFor={semesterId}>
            Semester
          </label>
          <SelectInput
            id={semesterId}
            value={semester}
            onChange={(event) => setChosen(event.target.value)}
          >
            <option value="">All semesters</option>
            {(semesters.data?.items ?? []).map((item) => (
              <option key={item.id} value={item.id}>
                {semesterLabel(item)}
              </option>
            ))}
            <option value="none">No semester</option>
          </SelectInput>
        </div>
      </div>
      <div className="type-cards">
        {TYPES.map((type) => (
          <article
            className="type-card"
            key={type.value}
            aria-labelledby={`${titleId}-${type.value}`}
          >
            <h3 id={`${titleId}-${type.value}`} className="type-card__name">
              {type.label}
            </h3>
            <dl className="type-card__counts">
              {views.map((view) => (
                <div key={view.key} className="type-card__count">
                  <dt>{view.label}</dt>
                  <dd>
                    <Link to={linkTo(view.key, type.value)}>
                      {view.by_research_type[type.value]}
                    </Link>
                  </dd>
                </div>
              ))}
            </dl>
          </article>
        ))}
      </div>
    </section>
  );
}
