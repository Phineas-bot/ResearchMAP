import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useState } from "react";

import { Button } from "../../ui/Button";
import { ErrorSummary, type SummaryItem } from "../../ui/ErrorSummary";
import { Field, SelectInput } from "../../ui/Field";
import { formLevelError } from "../../ui/forms";
import { ProblemNotice } from "../../ui/States";
import type { Me } from "../identity/api";
import { RULE_TYPES, SEVERITY } from "../compliance/labels";
import {
  createStandard,
  type RangeRuleType,
  type ResearchType,
  type Rule,
  type RuleType,
  type Severity,
  standardKeys,
  updateStandard,
} from "./api";
import { RESEARCH_TYPES } from "./labels";

const MAX_RULES = 100;
const CODE = /^[A-Z0-9_]{1,40}$/;
const RANGE_MAX = 1_000_000;
const MAX_ALTERNATIVES = 10;
const RANGE_TYPES: readonly RangeRuleType[] = [
  "PDF_PAGE_COUNT",
  "ABSTRACT_WORD_COUNT",
  "KEYWORD_COUNT",
  "MAIN_TEXT_WORD_COUNT",
];

function isRange(type: RuleType): type is RangeRuleType {
  return (RANGE_TYPES as readonly RuleType[]).includes(type);
}

interface RuleDraft {
  key: number;
  id: string;
  type: RuleType;
  title: string;
  severity: Severity;
  /** The section title, or the number of references or pages. */
  value: string;
  /** A required section's other titles, separated by commas (RM-107). */
  alternatives: string;
  /** A range check's limits; either may be empty, not both (RM-107). */
  minimum: string;
  maximum: string;
}

const PARAMETER: Record<
  "REQUIRED_SECTION" | "MIN_REFERENCE_COUNT" | "MAX_PDF_PAGE_COUNT",
  { label: string; hint?: string }
> = {
  REQUIRED_SECTION: {
    label: "Section title",
    hint: "Matched against whole lines, ignoring case, numbering such as “Chapter 2” and punctuation.",
  },
  MIN_REFERENCE_COUNT: { label: "Minimum number of references" },
  MAX_PDF_PAGE_COUNT: {
    label: "Maximum number of pages",
    hint: "Word files are reported as not evaluated.",
  },
};

const RANGE_HINT: Record<RangeRuleType, string> = {
  PDF_PAGE_COUNT:
    "Counts the PDF's pages. Word files are reported as not evaluated.",
  ABSTRACT_WORD_COUNT:
    "Counts the words from the Abstract heading to the keywords or the next heading.",
  KEYWORD_COUNT:
    "Counts the items in the line starting “Keywords:”, separated by commas or semicolons.",
  MAIN_TEXT_WORD_COUNT:
    "Counts the words from the Introduction or Chapter 1 heading to the References heading.",
};

const EMPTY = { alternatives: "", minimum: "", maximum: "" };

function listOf(value: string): string[] {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter((item) => item !== "");
}

/** React keys for rule rows; ids can change with the rule's type, keys can't. */
let lastKey = 0;
const newKey = () => ++lastKey;

function draftOf(rule: Rule, key: number): RuleDraft {
  const common = { key, id: rule.id, title: rule.title, ...EMPTY };
  switch (rule.type) {
    case "REQUIRED_SECTION":
      return {
        ...common,
        type: rule.type,
        severity: rule.severity,
        value: rule.section_title,
        alternatives: (rule.alternatives ?? []).join(", "),
      };
    case "MIN_REFERENCE_COUNT":
      return {
        ...common,
        type: rule.type,
        severity: rule.severity,
        value: String(rule.minimum),
      };
    case "MAX_PDF_PAGE_COUNT":
      return {
        ...common,
        type: rule.type,
        severity: rule.severity,
        value: String(rule.maximum),
      };
    default:
      return {
        ...common,
        type: rule.type,
        severity: "ERROR",
        value: "",
        minimum: rule.minimum === undefined ? "" : String(rule.minimum),
        maximum: rule.maximum === undefined ? "" : String(rule.maximum),
      };
  }
}

function ruleOf(draft: RuleDraft): Rule {
  const title = draft.title.trim();
  if (isRange(draft.type)) {
    return {
      id: draft.id,
      type: draft.type,
      title,
      ...(draft.minimum.trim() === ""
        ? {}
        : { minimum: Number(draft.minimum) }),
      ...(draft.maximum.trim() === ""
        ? {}
        : { maximum: Number(draft.maximum) }),
    };
  }
  const base = { id: draft.id, severity: draft.severity, title };
  switch (draft.type) {
    case "REQUIRED_SECTION": {
      const alternatives = listOf(draft.alternatives);
      return {
        ...base,
        type: draft.type,
        section_title: draft.value.trim(),
        ...(alternatives.length > 0 ? { alternatives } : {}),
      };
    }
    case "MIN_REFERENCE_COUNT":
      return { ...base, type: draft.type, minimum: Number(draft.value) };
    default:
      return {
        ...base,
        type: "MAX_PDF_PAGE_COUNT",
        maximum: Number(draft.value),
      };
  }
}

function wholeNumber(value: string, highest: number): boolean {
  const number = Number(value);
  return Number.isInteger(number) && number >= 0 && number <= highest;
}

/** A new rule's identifier stays with it through later versions of the standard. */
function freshId(type: RuleType, taken: readonly RuleDraft[]): string {
  const base = type.toLowerCase().replaceAll("_", "-");
  for (let n = 1; ; n++) {
    const candidate = `${base}-${n}`;
    if (!taken.some((rule) => rule.id === candidate)) return candidate;
  }
}

function ruleProblems(rule: RuleDraft, n: number): Record<string, string> {
  const issues: Record<string, string> = {};
  const title = rule.title.trim();
  if (!title) issues.title = `Give rule ${n} a title.`;
  else if (title.length > 200) {
    issues.title = "Keep the title to 200 characters or fewer.";
  }
  if (isRange(rule.type)) {
    const low = rule.minimum.trim();
    const high = rule.maximum.trim();
    const limit = RANGE_MAX.toLocaleString("en-GB");
    if (!low && !high) {
      issues.minimum = `Enter a minimum, a maximum or both for rule ${n}.`;
    }
    if (low && !wholeNumber(low, RANGE_MAX)) {
      issues.minimum = `Enter a whole number from 0 to ${limit}.`;
    }
    if (high && !wholeNumber(high, RANGE_MAX)) {
      issues.maximum = `Enter a whole number from 0 to ${limit}.`;
    }
    if (
      low &&
      high &&
      !issues.minimum &&
      !issues.maximum &&
      Number(low) > Number(high)
    ) {
      issues.maximum = `Rule ${n}'s maximum must be at least its minimum.`;
    }
    return issues;
  }
  if (rule.type === "REQUIRED_SECTION") {
    const section = rule.value.trim();
    if (!section) issues.value = `Enter the section title for rule ${n}.`;
    else if (section.length > 200) {
      issues.value = "Keep the section title to 200 characters or fewer.";
    }
    const others = listOf(rule.alternatives);
    if (others.length > MAX_ALTERNATIVES) {
      issues.alternatives = `List up to ${MAX_ALTERNATIVES} other titles.`;
    } else if (others.some((title) => title.length > 200)) {
      issues.alternatives = "Keep each title to 200 characters or fewer.";
    }
  } else {
    const lowest = rule.type === "MAX_PDF_PAGE_COUNT" ? 1 : 0;
    const number = Number(rule.value);
    if (
      rule.value.trim() === "" ||
      !Number.isInteger(number) ||
      number < lowest ||
      number > 10000
    ) {
      issues.value = `Enter a whole number from ${lowest} to 10,000.`;
    }
  }
  return issues;
}

/**
 * Create a standard for one exact scope, or edit a draft's rules. Rule order is the
 * order findings are reported in.
 */
export function StandardForm({
  me,
  facultyId,
  draft,
  onDone,
}: {
  me: Me;
  facultyId: string;
  /** The draft being edited; without one, the form creates a new standard. */
  draft?: { id: string; rules: readonly Rule[] };
  onDone: () => void;
}) {
  const formId = useId();
  const queryClient = useQueryClient();
  const [researchType, setResearchType] = useState<ResearchType>("BSC_PROJECT");
  const [code, setCode] = useState("");
  const [rules, setRules] = useState<RuleDraft[]>(() =>
    draft
      ? draft.rules.map((rule) => draftOf(rule, newKey()))
      : [
          {
            key: newKey(),
            id: "required-section-1",
            type: "REQUIRED_SECTION",
            title: "",
            severity: "WARNING",
            value: "",
            ...EMPTY,
          },
        ],
  );
  const [problems, setProblems] = useState<Record<string, string>>({});
  const [focusKey, setFocusKey] = useState(0);

  const mutation = useMutation({
    mutationFn: () => {
      const payload = rules.map(ruleOf);
      return draft
        ? updateStandard(me.csrf_token, draft.id, payload)
        : createStandard(me.csrf_token, {
            faculty_id: facultyId,
            research_type: researchType,
            submission_requirement_code: code.trim(),
            rules: payload,
          });
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: standardKeys.list(facultyId),
      });
      onDone();
    },
  });

  const fieldId = (name: string) => `${formId}-${name}`;
  const ruleFieldId = (rule: RuleDraft, name: string) =>
    `${formId}-rule-${rule.key}-${name}`;

  function changeRule(key: number, change: Partial<RuleDraft>) {
    setRules((current) =>
      current.map((rule) => (rule.key === key ? { ...rule, ...change } : rule)),
    );
    setProblems({});
    mutation.reset();
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const issues: Record<string, string> = {};
    if (!draft && !CODE.test(code.trim())) {
      issues.code =
        "Enter the requirement code in capital letters, digits and underscores, such as FINAL_REPORT.";
    }
    rules.forEach((rule, index) => {
      for (const [name, message] of Object.entries(
        ruleProblems(rule, index + 1),
      )) {
        issues[ruleFieldId(rule, name)] = message;
      }
    });
    setProblems(issues);
    if (Object.keys(issues).length > 0) {
      setFocusKey((count) => count + 1);
      return;
    }
    mutation.mutate();
  }

  const summary: SummaryItem[] = Object.entries(problems).map(
    ([key, message]) => ({
      fieldId: key === "code" ? fieldId("code") : key,
      message,
    }),
  );

  return (
    <form className="form standard-form" noValidate onSubmit={submit}>
      <ErrorSummary
        action={draft ? "saving the draft" : "creating the standard"}
        items={summary}
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The standard couldn't be saved. Nothing was changed."
      />
      {draft ? null : (
        <div className="standard-form__scope">
          <Field id={fieldId("type")} label="Research type">
            <SelectInput
              value={researchType}
              onChange={(event) =>
                setResearchType(event.target.value as ResearchType)
              }
            >
              {Object.entries(RESEARCH_TYPES).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </SelectInput>
          </Field>
          <Field
            id={fieldId("code")}
            label="Submission requirement code"
            hint="As the requirement is defined in the workflow, such as FINAL_REPORT."
            error={problems.code}
          >
            <input
              className="input mono"
              value={code}
              autoComplete="off"
              spellCheck={false}
              onChange={(event) => {
                setCode(event.target.value.toUpperCase());
                setProblems({});
                mutation.reset();
              }}
            />
          </Field>
        </div>
      )}
      <ol className="standard-rules">
        {rules.map((rule, index) => {
          const parameter = isRange(rule.type) ? null : PARAMETER[rule.type];
          return (
            <li key={rule.key}>
              <fieldset className="standard-rule">
                <legend className="standard-rule__legend">
                  Rule {index + 1}
                </legend>
                <div className="standard-rule__grid">
                  <Field id={ruleFieldId(rule, "type")} label="Check">
                    <SelectInput
                      value={rule.type}
                      onChange={(event) => {
                        const type = event.target.value as RuleType;
                        changeRule(rule.key, {
                          type,
                          value: "",
                          ...EMPTY,
                          id: freshId(
                            type,
                            rules.filter((other) => other.key !== rule.key),
                          ),
                        });
                      }}
                    >
                      {Object.entries(RULE_TYPES).map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </SelectInput>
                  </Field>
                  {parameter ? (
                    <Field id={ruleFieldId(rule, "severity")} label="Severity">
                      <SelectInput
                        value={rule.severity}
                        onChange={(event) =>
                          changeRule(rule.key, {
                            severity: event.target.value as Severity,
                          })
                        }
                      >
                        {Object.entries(SEVERITY).map(([value, label]) => (
                          <option key={value} value={value}>
                            {label}
                          </option>
                        ))}
                      </SelectInput>
                    </Field>
                  ) : null}
                </div>
                <Field
                  id={ruleFieldId(rule, "title")}
                  label="Title"
                  hint="Shown with each finding, such as “Includes a methodology section”."
                  error={problems[ruleFieldId(rule, "title")]}
                >
                  <input
                    className="input"
                    value={rule.title}
                    onChange={(event) =>
                      changeRule(rule.key, { title: event.target.value })
                    }
                  />
                </Field>
                {parameter ? (
                  <Field
                    id={ruleFieldId(rule, "value")}
                    label={parameter.label}
                    hint={parameter.hint}
                    error={problems[ruleFieldId(rule, "value")]}
                  >
                    <input
                      className="input"
                      inputMode={
                        rule.type === "REQUIRED_SECTION" ? undefined : "numeric"
                      }
                      value={rule.value}
                      onChange={(event) =>
                        changeRule(rule.key, { value: event.target.value })
                      }
                    />
                  </Field>
                ) : null}
                {rule.type === "REQUIRED_SECTION" ? (
                  <Field
                    id={ruleFieldId(rule, "alternatives")}
                    label="Other titles (optional)"
                    hint="Also accepted for this section, separated by commas, such as Related Work."
                    error={problems[ruleFieldId(rule, "alternatives")]}
                  >
                    <input
                      className="input"
                      value={rule.alternatives}
                      onChange={(event) =>
                        changeRule(rule.key, {
                          alternatives: event.target.value,
                        })
                      }
                    />
                  </Field>
                ) : null}
                {isRange(rule.type) ? (
                  <>
                    <p className="muted">
                      {RANGE_HINT[rule.type]} Below the minimum fails as an
                      error; above the maximum fails as a warning.
                    </p>
                    <div className="standard-rule__grid">
                      <Field
                        id={ruleFieldId(rule, "minimum")}
                        label="Minimum (optional)"
                        error={problems[ruleFieldId(rule, "minimum")]}
                      >
                        <input
                          className="input"
                          inputMode="numeric"
                          value={rule.minimum}
                          onChange={(event) =>
                            changeRule(rule.key, {
                              minimum: event.target.value,
                            })
                          }
                        />
                      </Field>
                      <Field
                        id={ruleFieldId(rule, "maximum")}
                        label="Maximum (optional)"
                        error={problems[ruleFieldId(rule, "maximum")]}
                      >
                        <input
                          className="input"
                          inputMode="numeric"
                          value={rule.maximum}
                          onChange={(event) =>
                            changeRule(rule.key, {
                              maximum: event.target.value,
                            })
                          }
                        />
                      </Field>
                    </div>
                  </>
                ) : null}
                {rules.length > 1 ? (
                  <div className="standard-rule__actions">
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        setRules((current) =>
                          current.filter((other) => other.key !== rule.key),
                        );
                        setProblems({});
                      }}
                    >
                      Remove rule {index + 1}
                    </Button>
                  </div>
                ) : null}
              </fieldset>
            </li>
          );
        })}
      </ol>
      {rules.length < MAX_RULES ? (
        <div>
          <Button
            size="sm"
            onClick={() =>
              setRules((current) => [
                ...current,
                {
                  key: newKey(),
                  id: freshId("REQUIRED_SECTION", current),
                  type: "REQUIRED_SECTION",
                  title: "",
                  severity: "WARNING",
                  value: "",
                  ...EMPTY,
                },
              ])
            }
          >
            Add rule
          </Button>
        </div>
      ) : null}
      <div className="form-actions">
        <Button variant="secondary" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          {mutation.isPending
            ? "Saving…"
            : draft
              ? "Save draft"
              : "Create draft"}
        </Button>
      </div>
    </form>
  );
}
