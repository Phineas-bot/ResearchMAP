import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type ChangeEvent, useId, useState } from "react";
import { useFieldArray, useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { Button } from "../../ui/Button";
import { ErrorSummary, type SummaryItem } from "../../ui/ErrorSummary";
import { Field, SelectInput } from "../../ui/Field";
import { formLevelError, serverFieldErrorPaths } from "../../ui/forms";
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

interface StandardFormValues {
  research_type: ResearchType;
  code: string;
  rules: RuleDraft[];
}

const RULE_FIELDS = [
  "title",
  "value",
  "alternatives",
  "minimum",
  "maximum",
] as const;
type RuleField = (typeof RULE_FIELDS)[number];

/**
 * The form's schema. Each rule is checked by `ruleProblems`, so a message can name the
 * rule's position ("Give rule 2 a title."); the code is checked only when creating.
 */
function standardSchema(
  creating: boolean,
): z.ZodType<StandardFormValues, StandardFormValues> {
  return z
    .object({
      research_type: z.enum([
        "BSC_PROJECT",
        "MASTERS_THESIS",
        "FACULTY_RESEARCH",
      ]),
      code: z.string(),
      rules: z.array(z.custom<RuleDraft>()).min(1).max(MAX_RULES),
    })
    .superRefine((values, context) => {
      if (creating && !CODE.test(values.code.trim().toUpperCase())) {
        context.addIssue({
          code: "custom",
          path: ["code"],
          message:
            "Enter the requirement code in capital letters, digits and underscores, such as FINAL_REPORT.",
        });
      }
      values.rules.forEach((rule, index) => {
        for (const [field, message] of Object.entries(
          ruleProblems(rule, index + 1),
        )) {
          context.addIssue({
            code: "custom",
            path: ["rules", index, field],
            message,
          });
        }
      });
    });
}

/** Where a server field error belongs: the API names a rule's fields by its own schema. */
function ruleFieldOf(rule: RuleDraft, apiField: string): RuleField | null {
  switch (apiField) {
    case "title":
    case "alternatives":
      return apiField;
    case "section_title":
      return "value";
    case "minimum":
    case "maximum":
      return isRange(rule.type) ? apiField : "value";
    default:
      return null;
  }
}

function blankRule(taken: readonly RuleDraft[]): RuleDraft {
  return {
    key: newKey(),
    id: freshId("REQUIRED_SECTION", taken),
    type: "REQUIRED_SECTION",
    title: "",
    severity: "WARNING",
    value: "",
    ...EMPTY,
  };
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
  const [focusKey, setFocusKey] = useState(0);
  const form = useForm<StandardFormValues>({
    resolver: zodResolver(standardSchema(!draft)),
    shouldFocusError: false,
    defaultValues: {
      research_type: "BSC_PROJECT",
      code: "",
      rules: draft
        ? draft.rules.map((rule) => draftOf(rule, newKey()))
        : [{ ...blankRule([]), id: "required-section-1" }],
    },
  });
  const { fields, append, remove } = useFieldArray({
    control: form.control,
    name: "rules",
    keyName: "fieldKey",
  });
  const rules = useWatch({ control: form.control, name: "rules" });
  const errors = form.formState.errors;

  const fieldId = (name: string) => `${formId}-${name}`;
  const ruleFieldId = (key: number, name: string) =>
    `${formId}-rule-${key}-${name}`;

  const mutation = useMutation({
    mutationFn: (values: StandardFormValues) => {
      const payload = values.rules.map(ruleOf);
      return draft
        ? updateStandard(me.csrf_token, draft.id, payload)
        : createStandard(me.csrf_token, {
            faculty_id: facultyId,
            research_type: values.research_type,
            submission_requirement_code: values.code.trim().toUpperCase(),
            rules: payload,
          });
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: standardKeys.list(facultyId),
      });
      onDone();
    },
    onError: (error) => {
      const current = form.getValues("rules");
      const other: string[] = [];
      const found = serverFieldErrorPaths(error);
      for (const { field, message } of found) {
        const parts = field.split(".");
        if (field === "submission_requirement_code") {
          form.setError("code", { type: "server", message });
          continue;
        }
        const index = Number(parts[1]);
        const rule = parts[0] === "rules" ? current[index] : undefined;
        const target = rule ? ruleFieldOf(rule, parts[parts.length - 1]) : null;
        if (target) {
          form.setError(`rules.${index}.${target}`, {
            type: "server",
            message,
          });
        } else {
          other.push(message);
        }
      }
      if (other.length > 0) {
        form.setError("root.server", {
          type: "server",
          message: other.join(" "),
        });
      }
      if (found.length > 0) setFocusKey((count) => count + 1);
    },
  });

  const summary: SummaryItem[] = [
    ...(errors.code?.message
      ? [{ fieldId: fieldId("code"), message: errors.code.message }]
      : []),
    ...fields.flatMap((field, index) =>
      RULE_FIELDS.flatMap((name) => {
        const message = errors.rules?.[index]?.[name]?.message;
        return message
          ? [{ fieldId: ruleFieldId(field.key, name), message }]
          : [];
      }),
    ),
    ...(errors.root?.server?.message
      ? [{ message: errors.root.server.message }]
      : []),
  ];

  function edited() {
    mutation.reset();
  }

  return (
    <form
      className="form standard-form"
      noValidate
      onSubmit={form.handleSubmit(
        (values) => mutation.mutate(values),
        () => setFocusKey((count) => count + 1),
      )}
    >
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
            <SelectInput {...form.register("research_type")}>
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
            error={errors.code?.message}
          >
            <input
              className="input mono"
              autoComplete="off"
              spellCheck={false}
              {...form.register("code", {
                onChange: (event: ChangeEvent<HTMLInputElement>) => {
                  form.setValue("code", event.target.value.toUpperCase());
                  edited();
                },
              })}
            />
          </Field>
        </div>
      )}
      <ol className="standard-rules">
        {fields.map((field, index) => {
          const rule = rules[index] ?? field;
          const parameter = isRange(rule.type) ? null : PARAMETER[rule.type];
          const ruleErrors = errors.rules?.[index];
          return (
            <li key={field.fieldKey}>
              <fieldset className="standard-rule">
                <legend className="standard-rule__legend">
                  Rule {index + 1}
                </legend>
                <div className="standard-rule__grid">
                  <Field id={ruleFieldId(field.key, "type")} label="Check">
                    <SelectInput
                      {...form.register(`rules.${index}.type`, {
                        onChange: (event: ChangeEvent<HTMLSelectElement>) => {
                          const type = event.target.value as RuleType;
                          const others = form
                            .getValues("rules")
                            .filter((_, other) => other !== index);
                          form.setValue(
                            `rules.${index}.id`,
                            freshId(type, others),
                          );
                          form.setValue(`rules.${index}.value`, "");
                          form.setValue(`rules.${index}.alternatives`, "");
                          form.setValue(`rules.${index}.minimum`, "");
                          form.setValue(`rules.${index}.maximum`, "");
                          form.clearErrors(`rules.${index}`);
                          edited();
                        },
                      })}
                    >
                      {Object.entries(RULE_TYPES).map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </SelectInput>
                  </Field>
                  {parameter ? (
                    <Field
                      id={ruleFieldId(field.key, "severity")}
                      label="Severity"
                    >
                      <SelectInput
                        {...form.register(`rules.${index}.severity`, {
                          onChange: edited,
                        })}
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
                  id={ruleFieldId(field.key, "title")}
                  label="Title"
                  hint="Shown with each finding, such as “Includes a methodology section”."
                  error={ruleErrors?.title?.message}
                >
                  <input
                    className="input"
                    {...form.register(`rules.${index}.title`, {
                      onChange: edited,
                    })}
                  />
                </Field>
                {parameter ? (
                  <Field
                    id={ruleFieldId(field.key, "value")}
                    label={parameter.label}
                    hint={parameter.hint}
                    error={ruleErrors?.value?.message}
                  >
                    <input
                      className="input"
                      inputMode={
                        rule.type === "REQUIRED_SECTION" ? undefined : "numeric"
                      }
                      {...form.register(`rules.${index}.value`, {
                        onChange: edited,
                      })}
                    />
                  </Field>
                ) : null}
                {rule.type === "REQUIRED_SECTION" ? (
                  <Field
                    id={ruleFieldId(field.key, "alternatives")}
                    label="Other titles (optional)"
                    hint="Also accepted for this section, separated by commas, such as Related Work."
                    error={ruleErrors?.alternatives?.message}
                  >
                    <input
                      className="input"
                      {...form.register(`rules.${index}.alternatives`, {
                        onChange: edited,
                      })}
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
                        id={ruleFieldId(field.key, "minimum")}
                        label="Minimum (optional)"
                        error={ruleErrors?.minimum?.message}
                      >
                        <input
                          className="input"
                          inputMode="numeric"
                          {...form.register(`rules.${index}.minimum`, {
                            onChange: edited,
                          })}
                        />
                      </Field>
                      <Field
                        id={ruleFieldId(field.key, "maximum")}
                        label="Maximum (optional)"
                        error={ruleErrors?.maximum?.message}
                      >
                        <input
                          className="input"
                          inputMode="numeric"
                          {...form.register(`rules.${index}.maximum`, {
                            onChange: edited,
                          })}
                        />
                      </Field>
                    </div>
                  </>
                ) : null}
                {fields.length > 1 ? (
                  <div className="standard-rule__actions">
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        remove(index);
                        form.clearErrors();
                        edited();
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
      {fields.length < MAX_RULES ? (
        <div>
          <Button
            size="sm"
            onClick={() => append(blankRule(form.getValues("rules")))}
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
