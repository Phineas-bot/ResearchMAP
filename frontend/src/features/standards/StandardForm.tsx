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

interface RuleDraft {
  key: number;
  id: string;
  type: RuleType;
  title: string;
  severity: Severity;
  /** The section title, or the number of references or pages. */
  value: string;
}

const PARAMETER: Record<RuleType, { label: string; hint?: string }> = {
  REQUIRED_SECTION: {
    label: "Section title",
    hint: "Matched against extracted headings, ignoring case.",
  },
  MIN_REFERENCE_COUNT: { label: "Minimum number of references" },
  MAX_PDF_PAGE_COUNT: {
    label: "Maximum number of pages",
    hint: "Word files are reported as not evaluated.",
  },
};

/** React keys for rule rows; ids can change with the rule's type, keys can't. */
let lastKey = 0;
const newKey = () => ++lastKey;

function draftOf(rule: Rule, key: number): RuleDraft {
  return {
    key,
    id: rule.id,
    type: rule.type,
    title: rule.title,
    severity: rule.severity,
    value:
      rule.type === "REQUIRED_SECTION"
        ? rule.section_title
        : String(
            rule.type === "MIN_REFERENCE_COUNT" ? rule.minimum : rule.maximum,
          ),
  };
}

function ruleOf(draft: RuleDraft): Rule {
  const base = {
    id: draft.id,
    severity: draft.severity,
    title: draft.title.trim(),
  };
  switch (draft.type) {
    case "REQUIRED_SECTION":
      return { ...base, type: draft.type, section_title: draft.value.trim() };
    case "MIN_REFERENCE_COUNT":
      return { ...base, type: draft.type, minimum: Number(draft.value) };
    case "MAX_PDF_PAGE_COUNT":
      return { ...base, type: draft.type, maximum: Number(draft.value) };
  }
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
  if (rule.type === "REQUIRED_SECTION") {
    const section = rule.value.trim();
    if (!section) issues.value = `Enter the section title for rule ${n}.`;
    else if (section.length > 200) {
      issues.value = "Keep the section title to 200 characters or fewer.";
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
          const parameter = PARAMETER[rule.type];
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
