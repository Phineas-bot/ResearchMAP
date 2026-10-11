import { type ReactNode, useId } from "react";

import { SelectInput } from "../../ui/Field";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { RESEARCH_TYPE_LABELS, type ResearchType } from "../proposals/api";
import { semesterLabel, type SemesterSummary } from "./api";
import { type ResearchFilter, useSemesters } from "./filters";

type TypeChoice = ResearchType | "all";

const TYPE_OPTIONS: { value: TypeChoice; label: string }[] = [
  { value: "all", label: "All" },
  { value: "BSC_PROJECT", label: "BSc" },
  { value: "MASTERS_THESIS", label: "Master's" },
  { value: "FACULTY_RESEARCH", label: "Faculty research" },
];

/**
 * The research type and semester filter above a staff list (RM-105). `children` is
 * the list's count, which follows the filter.
 */
export function ResearchFilterBar({
  filter,
  onChange,
  children,
}: {
  filter: ResearchFilter;
  onChange: (next: ResearchFilter) => void;
  children?: ReactNode;
}) {
  const semesterId = useId();
  const semesters = useSemesters();
  return (
    <div className="filter-bar" role="group" aria-label="Filters">
      <div className="filter-bar__field">
        <span className="filter-bar__label" aria-hidden="true">
          Research type
        </span>
        <SegmentedControl
          label="Research type"
          value={filter.researchType ?? "all"}
          options={TYPE_OPTIONS}
          onValueChange={(next) =>
            onChange({
              ...filter,
              researchType: next === "all" ? null : next,
            })
          }
        />
      </div>
      <div className="filter-bar__field">
        <label className="filter-bar__label" htmlFor={semesterId}>
          Semester
        </label>
        <SelectInput
          id={semesterId}
          value={filter.semester ?? ""}
          onChange={(event) =>
            onChange({ ...filter, semester: event.target.value || null })
          }
        >
          <option value="">All semesters</option>
          {(semesters.data?.items ?? []).map((semester) => (
            <option key={semester.id} value={semester.id}>
              {semesterLabel(semester)}
            </option>
          ))}
          <option value="none">No semester</option>
        </SelectInput>
      </div>
      {children ? <div className="filter-bar__summary">{children}</div> : null}
    </div>
  );
}

/** The research type and semester beside a row's owner or department. */
export function ResearchChips({
  researchType,
  semester,
}: {
  researchType: ResearchType;
  semester?: Pick<SemesterSummary, "name"> | null;
}) {
  return (
    <>
      <span className="chip chip--meta">
        {RESEARCH_TYPE_LABELS[researchType]}
      </span>
      {semester ? (
        <span className="chip chip--meta">{semester.name}</span>
      ) : null}
    </>
  );
}
