import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link } from "react-router-dom";
import { z } from "zod";

import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field, SelectInput } from "../../ui/Field";
import {
  applyServerErrors,
  formLevelError,
  summaryItems,
} from "../../ui/forms";
import { Notice, ProblemNotice } from "../../ui/States";
import type { Me } from "../identity/api";
import { utcFromLocalInput } from "../standards/labels";
import type { ResearchOutput, SubmissionList } from "../submissions/api";
import {
  createPublicationRequest,
  type MetadataField,
  publicationKeys,
  type PublicationOptions,
  type PublicationRequest,
} from "./api";

const metadataField = z.enum([
  "TITLE",
  "PUBLIC_SUMMARY",
  "RESEARCH_TYPE",
  "OUTPUT_TYPE",
  "FACULTY",
  "DEPARTMENT",
]);
const schema = z
  .object({
    metadataFields: z
      .array(metadataField)
      .min(1, "Select at least one metadata field."),
    publicSummary: z
      .string()
      .trim()
      .max(2000, "Keep the public summary to 2,000 characters or fewer."),
    rightsBasis: z
      .string()
      .trim()
      .min(10, "Explain the rights basis in at least 10 characters.")
      .max(2000, "Keep the rights basis to 2,000 characters or fewer."),
    fullTextPermission: z.boolean(),
    sourceVersionId: z.string(),
    embargoScope: z.enum(["NONE", "FULL_TEXT", "ALL_CONTENT"]),
    embargoUntil: z.string(),
    authorIds: z.array(z.string()),
    areaIds: z.array(z.string()),
  })
  .superRefine((value, context) => {
    if (!value.metadataFields.includes("TITLE")) {
      context.addIssue({
        code: "custom",
        path: ["metadataFields"],
        message: "Title is required for a public record.",
      });
    }
    if (
      value.metadataFields.includes("PUBLIC_SUMMARY") &&
      !value.publicSummary
    ) {
      context.addIssue({
        code: "custom",
        path: ["publicSummary"],
        message: "Enter the approved public summary.",
      });
    }
    if (value.fullTextPermission && !value.sourceVersionId) {
      context.addIssue({
        code: "custom",
        path: ["sourceVersionId"],
        message: "Choose the exact clean source version.",
      });
    }
    if (value.embargoScope === "FULL_TEXT" && !value.fullTextPermission) {
      context.addIssue({
        code: "custom",
        path: ["embargoScope"],
        message: "A full-text embargo requires full-text permission.",
      });
    }
    if (value.embargoScope !== "NONE") {
      const date = utcFromLocalInput(value.embargoUntil);
      if (date === null || date.getTime() <= Date.now()) {
        context.addIssue({
          code: "custom",
          path: ["embargoUntil"],
          message: "Choose a future UTC embargo release time.",
        });
      }
    }
  });
type Values = z.infer<typeof schema>;

const FIELD_OPTIONS: readonly { value: MetadataField; label: string }[] = [
  { value: "TITLE", label: "Title" },
  { value: "PUBLIC_SUMMARY", label: "Public summary" },
  { value: "RESEARCH_TYPE", label: "Research type" },
  { value: "OUTPUT_TYPE", label: "Output type" },
  { value: "FACULTY", label: "Faculty" },
  { value: "DEPARTMENT", label: "Department" },
];

export function PublicationRequestForm({
  me,
  output,
  sources,
  options,
}: {
  me: Me;
  output: ResearchOutput;
  sources: SubmissionList;
  options: PublicationOptions;
}) {
  const metadataId = useId();
  const authorsId = useId();
  const areasId = useId();
  const summaryId = useId();
  const rightsId = useId();
  const fullTextId = useId();
  const sourceId = useId();
  const embargoScopeId = useId();
  const embargoUntilId = useId();
  const queryClient = useQueryClient();
  const attempt = useRef<string | null>(null);
  const [focusKey, setFocusKey] = useState(0);
  const [recorded, setRecorded] = useState<PublicationRequest | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    shouldFocusError: false,
    defaultValues: {
      metadataFields: FIELD_OPTIONS.map((item) => item.value),
      publicSummary: "",
      rightsBasis: "",
      fullTextPermission: false,
      sourceVersionId: "",
      embargoScope: "NONE",
      embargoUntil: "",
      authorIds: options.authors.map((author) => author.id),
      areaIds: options.research_areas.map((area) => area.id),
    },
  });
  const fields = [
    {
      name: "metadataFields" as const,
      id: metadataId,
      label: "Public metadata",
      server: "metadata_fields",
    },
    {
      name: "publicSummary" as const,
      id: summaryId,
      label: "Public summary",
      server: "public_summary",
    },
    {
      name: "rightsBasis" as const,
      id: rightsId,
      label: "Rights basis",
      server: "rights_basis",
    },
    {
      name: "sourceVersionId" as const,
      id: sourceId,
      label: "Source version",
      server: "source_submission_version_id",
    },
    {
      name: "embargoScope" as const,
      id: embargoScopeId,
      label: "Embargo",
      server: "embargo",
    },
    {
      name: "embargoUntil" as const,
      id: embargoUntilId,
      label: "Embargo release (UTC)",
      server: "embargo",
    },
    {
      name: "authorIds" as const,
      id: authorsId,
      label: "Public authors",
      server: "author_user_ids",
    },
    {
      name: "areaIds" as const,
      id: areasId,
      label: "Research areas",
      server: "research_area_ids",
    },
  ];
  const values = useWatch({ control: form.control });
  const summaryField = form.register("publicSummary");
  const rightsField = form.register("rightsBasis");
  const cleanVersions = sources.items.flatMap((submission) =>
    submission.versions.filter((version) => version.scan_status === "CLEAN"),
  );
  const mutation = useMutation({
    mutationFn: (input: Values) => {
      attempt.current ??= crypto.randomUUID();
      const embargoDate =
        input.embargoScope === "NONE"
          ? null
          : utcFromLocalInput(input.embargoUntil);
      return createPublicationRequest(
        me.csrf_token,
        output.id,
        attempt.current,
        {
          metadata_fields: input.metadataFields,
          public_summary: input.metadataFields.includes("PUBLIC_SUMMARY")
            ? input.publicSummary.trim()
            : null,
          rights_basis: input.rightsBasis.trim(),
          full_text_permission: input.fullTextPermission,
          source_submission_version_id: input.fullTextPermission
            ? input.sourceVersionId
            : null,
          embargo: {
            scope: input.embargoScope,
            until: embargoDate?.toISOString() ?? null,
          },
          // Listed order: the lead first, then co-researchers.
          author_user_ids: options.authors
            .filter((author) => input.authorIds.includes(author.id))
            .map((author) => author.id),
          research_area_ids: options.research_areas
            .filter((area) => input.areaIds.includes(area.id))
            .map((area) => area.id),
        },
      );
    },
    onSuccess: (request) => {
      attempt.current = null;
      setRecorded(request);
      void queryClient.invalidateQueries({ queryKey: publicationKeys.all });
    },
    onError: (error) => {
      if (applyServerErrors(error, form.setError, fields)) {
        setFocusKey((value) => value + 1);
      }
    },
  });

  function changed() {
    attempt.current = null;
    mutation.reset();
  }

  if (recorded) {
    return (
      <Notice tone="success" title="Publication request recorded" role="status">
        The rights evidence, selected fields, file intent and embargo are now
        frozen for faculty review.{" "}
        <Link to={"/research-works/" + recorded.research_work.id}>
          Return to the research work
        </Link>
        .
      </Notice>
    );
  }

  return (
    <form
      className="panel panel__body form publication-request-form"
      noValidate
      onSubmit={form.handleSubmit(
        (input) => mutation.mutate(input),
        () => setFocusKey((value) => value + 1),
      )}
    >
      <ErrorSummary
        action="requesting publication"
        items={summaryItems(form.formState.errors, fields)}
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The publication request couldn't be recorded. Nothing was published."
      />
      <fieldset
        className="publication-fields"
        id={metadataId}
        aria-describedby={
          form.formState.errors.metadataFields
            ? metadataId + "-error"
            : undefined
        }
      >
        <legend>Public metadata</legend>
        <p className="field__hint">
          Only selected values are copied into the public projection after
          approval.
        </p>
        {FIELD_OPTIONS.map((item) => (
          <label key={item.value}>
            <input
              type="checkbox"
              value={item.value}
              {...form.register("metadataFields")}
              onChange={(event) => {
                void form.register("metadataFields").onChange(event);
                changed();
              }}
            />
            <span>{item.label}</span>
          </label>
        ))}
        {form.formState.errors.metadataFields?.message ? (
          <p className="field__error" id={metadataId + "-error"}>
            {form.formState.errors.metadataFields.message}
          </p>
        ) : null}
      </fieldset>
      <fieldset
        className="publication-fields"
        id={authorsId}
        aria-describedby={
          form.formState.errors.authorIds ? authorsId + "-error" : undefined
        }
      >
        <legend>Public authors</legend>
        <p className="field__hint">
          The lead researcher and current co-researchers. Only their display
          names are published, never contact details or account identifiers.
        </p>
        {options.authors.map((author) => (
          <label key={author.id}>
            <input
              type="checkbox"
              value={author.id}
              {...form.register("authorIds")}
              onChange={(event) => {
                void form.register("authorIds").onChange(event);
                changed();
              }}
            />
            <span>
              {author.display_name}
              <span className="muted">
                {author.contribution_role === "lead"
                  ? " · Lead researcher"
                  : " · Co-researcher"}
              </span>
            </span>
          </label>
        ))}
        {form.formState.errors.authorIds?.message ? (
          <p className="field__error" id={authorsId + "-error"}>
            {form.formState.errors.authorIds.message}
          </p>
        ) : null}
      </fieldset>
      <fieldset
        className="publication-fields"
        id={areasId}
        aria-describedby={
          form.formState.errors.areaIds ? areasId + "-error" : undefined
        }
      >
        <legend>Research areas</legend>
        {options.research_areas.length ? (
          <>
            <p className="field__hint">
              Only areas a person has verified for this work can be published.
            </p>
            {options.research_areas.map((area) => (
              <label key={area.id}>
                <input
                  type="checkbox"
                  value={area.id}
                  {...form.register("areaIds")}
                  onChange={(event) => {
                    void form.register("areaIds").onChange(event);
                    changed();
                  }}
                />
                <span>{area.name}</span>
              </label>
            ))}
          </>
        ) : (
          <p className="field__hint">
            No research area has been verified for this work, so none will be
            published.
          </p>
        )}
        {form.formState.errors.areaIds?.message ? (
          <p className="field__error" id={areasId + "-error"}>
            {form.formState.errors.areaIds.message}
          </p>
        ) : null}
      </fieldset>
      {values.metadataFields?.includes("PUBLIC_SUMMARY") ? (
        <Field
          id={summaryId}
          label="Public summary"
          hint="Write only what may appear publicly. Internal review evidence is never copied."
          error={form.formState.errors.publicSummary?.message}
          aside={
            <span className="num">
              {(values.publicSummary ?? "")
                .trim()
                .length.toLocaleString("en-GB")}{" "}
              of 2,000
            </span>
          }
        >
          <textarea
            className="input input--writing"
            rows={5}
            {...summaryField}
            onChange={(event) => {
              void summaryField.onChange(event);
              changed();
            }}
          />
        </Field>
      ) : null}
      <Field
        id={rightsId}
        label="Rights basis"
        hint="State who owns the output and why the institution may release the selected content."
        error={form.formState.errors.rightsBasis?.message}
        aside={
          <span className="num">
            {(values.rightsBasis ?? "").trim().length.toLocaleString("en-GB")}{" "}
            of 2,000
          </span>
        }
      >
        <textarea
          className="input input--writing"
          rows={5}
          {...rightsField}
          onChange={(event) => {
            void rightsField.onChange(event);
            changed();
          }}
        />
      </Field>
      <fieldset className="publication-file-intent">
        <legend>File intent</legend>
        <label htmlFor={fullTextId}>
          <input
            id={fullTextId}
            type="checkbox"
            {...form.register("fullTextPermission")}
            onChange={(event) => {
              void form.register("fullTextPermission").onChange(event);
              changed();
            }}
          />
          <span>Permit publication of one exact full-text file</span>
        </label>
        {values.fullTextPermission ? (
          <Field
            id={sourceId}
            label="Exact clean source version"
            hint="The approved projection retains this immutable version and checksum."
            error={form.formState.errors.sourceVersionId?.message}
          >
            <SelectInput
              {...form.register("sourceVersionId")}
              onChange={(event) => {
                void form.register("sourceVersionId").onChange(event);
                changed();
              }}
            >
              <option value="">Choose a version</option>
              {cleanVersions.map((version) => (
                <option key={version.id} value={version.id}>
                  {"v" +
                    version.version_number +
                    " - " +
                    version.original_filename}
                </option>
              ))}
            </SelectInput>
          </Field>
        ) : null}
      </fieldset>
      <Field
        id={embargoScopeId}
        label="Embargo"
        hint="Choose whether metadata or only full text stays withheld until a future UTC time."
        error={form.formState.errors.embargoScope?.message}
      >
        <SelectInput
          {...form.register("embargoScope")}
          onChange={(event) => {
            void form.register("embargoScope").onChange(event);
            changed();
          }}
        >
          <option value="NONE">No embargo</option>
          <option value="FULL_TEXT">Withhold full text</option>
          <option value="ALL_CONTENT">Withhold all public content</option>
        </SelectInput>
      </Field>
      {values.embargoScope !== "NONE" ? (
        <Field
          id={embargoUntilId}
          label="Embargo release (UTC)"
          hint="Entered and recorded as UTC."
          error={form.formState.errors.embargoUntil?.message}
        >
          <input
            className="input"
            type="datetime-local"
            {...form.register("embargoUntil")}
            onChange={(event) => {
              void form.register("embargoUntil").onChange(event);
              changed();
            }}
          />
        </Field>
      ) : null}
      <p className="muted">
        The request stays internal. Only an approved PublicationRecord can feed
        public access.
      </p>
      <div className="form-actions form-actions--sticky">
        <Button asChild variant="secondary">
          <Link to={"/research-works/" + output.research_work_id}>Cancel</Link>
        </Button>
        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          {mutation.isPending ? "Requesting..." : "Request publication"}
        </Button>
      </div>
    </form>
  );
}
