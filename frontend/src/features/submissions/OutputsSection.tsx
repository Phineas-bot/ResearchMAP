import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { isApiProblemError } from "../../api/client";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field, SelectInput } from "../../ui/Field";
import { formLevelError, serverFieldErrors } from "../../ui/forms";
import { ProblemNotice, Skeleton } from "../../ui/States";
import { When } from "../../ui/When";
import type { Me } from "../identity/api";
import { GitHubRepositoryPanel } from "../integrations/GitHubRepositoryPanel";
import {
  createOutput,
  OUTPUT_TYPE_LABELS,
  type OutputList,
  type OutputType,
  submissionKeys,
} from "./api";
import { useOutputs } from "./queries";

const TITLE_MAX = 300;
const DESCRIPTION_MAX = 2000;

/** Adds one output of an allowed type; the key makes a retry after a lost response safe. */
function AddOutputForm({
  me,
  workId,
  outputs,
  onDone,
}: {
  me: Me;
  workId: string;
  outputs: OutputList;
  onDone: () => void;
}) {
  const typeId = useId();
  const titleId = useId();
  const descriptionId = useId();
  const queryClient = useQueryClient();
  const [outputType, setOutputType] = useState<OutputType | "">("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [problems, setProblems] = useState<Record<string, string>>({});
  const [focusKey, setFocusKey] = useState(0);
  const attempt = useRef<string | null>(null);

  const mutation = useMutation({
    mutationFn: () => {
      attempt.current ??= crypto.randomUUID();
      return createOutput(me.csrf_token, workId, {
        outputType: outputType as OutputType,
        title,
        description,
        idempotencyKey: attempt.current,
      });
    },
    onSuccess: () => {
      attempt.current = null;
      void queryClient.invalidateQueries({
        queryKey: submissionKeys.outputs(workId),
      });
      onDone();
    },
    onError: (error) => {
      if (!isApiProblemError(error)) return;
      attempt.current = null;
      const fields = serverFieldErrors(error);
      if (fields.length > 0) {
        setProblems(
          Object.fromEntries(fields.map((item) => [item.field, item.message])),
        );
        setFocusKey((count) => count + 1);
      }
    },
  });

  function changed() {
    attempt.current = null;
    setProblems({});
    mutation.reset();
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const found: Record<string, string> = {};
    if (!outputType) found.output_type = "Choose a type.";
    if (!title.trim()) found.title = "Enter a title.";
    else if (title.trim().length > TITLE_MAX) {
      found.title = "Keep the title to 300 characters or fewer.";
    }
    if (description.trim().length > DESCRIPTION_MAX) {
      found.description = "Keep the description to 2,000 characters or fewer.";
    }
    setProblems(found);
    if (Object.keys(found).length > 0) {
      setFocusKey((count) => count + 1);
      return;
    }
    mutation.mutate();
  }

  const summary = [
    problems.output_type
      ? { fieldId: typeId, label: "Type", message: problems.output_type }
      : null,
    problems.title
      ? { fieldId: titleId, label: "Title", message: problems.title }
      : null,
    problems.description
      ? {
          fieldId: descriptionId,
          label: "Description",
          message: problems.description,
        }
      : null,
  ].filter((item) => item !== null);

  return (
    <form className="form output-form" noValidate onSubmit={submit}>
      <h3 className="output-form__title">Add output</h3>
      <ErrorSummary
        action="adding the output"
        items={summary}
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The output couldn't be added. Nothing was changed."
      />
      <Field
        id={typeId}
        label="Type"
        hint="Only the types this research allows are listed."
        error={problems.output_type}
      >
        <SelectInput
          value={outputType}
          onChange={(event) => {
            setOutputType(event.target.value as OutputType | "");
            changed();
          }}
        >
          <option value="">Choose a type</option>
          {outputs.allowed_types.map((type) => (
            <option key={type} value={type}>
              {OUTPUT_TYPE_LABELS[type]}
            </option>
          ))}
        </SelectInput>
      </Field>
      <Field id={titleId} label="Title" error={problems.title}>
        <input
          className="input"
          value={title}
          onChange={(event) => {
            setTitle(event.target.value);
            changed();
          }}
        />
      </Field>
      <Field
        id={descriptionId}
        label="Description (optional)"
        error={problems.description}
        aside={
          <span className="num">
            {description.trim().length.toLocaleString("en-GB")} of 2,000
          </span>
        }
      >
        <textarea
          className="input"
          rows={3}
          value={description}
          onChange={(event) => {
            setDescription(event.target.value);
            changed();
          }}
        />
      </Field>
      <div className="form-actions">
        <Button variant="secondary" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          {mutation.isPending ? "Adding…" : "Add output"}
        </Button>
      </div>
    </form>
  );
}

/**
 * What the work produces: articles, datasets, software and more. Internal records with
 * the work's visibility; publishing one needs the separate publication approval.
 */
export function OutputsSection({
  me,
  workId,
  canRequestPublication,
}: {
  me: Me;
  workId: string;
  canRequestPublication: boolean;
}) {
  const titleId = useId();
  const outputs = useOutputs(workId);
  const [adding, setAdding] = useState(false);

  return (
    <section className="section" aria-labelledby={titleId}>
      <div className="section__head">
        <h2 id={titleId} className="section__title">
          Outputs
        </h2>
        {outputs.data?.can_create && !adding ? (
          <Button variant="secondary" onClick={() => setAdding(true)}>
            Add output
          </Button>
        ) : null}
      </div>
      {outputs.isPending ? (
        <Skeleton label="Loading outputs…" rows={2} />
      ) : outputs.isError ? (
        <ProblemNotice
          error={outputs.error}
          title="The outputs couldn't be loaded"
          fallback="Nothing was changed. Try again in a moment."
          onRetry={() => void outputs.refetch()}
        />
      ) : (
        <>
          {adding ? (
            <div className="panel panel__body">
              <AddOutputForm
                me={me}
                workId={workId}
                outputs={outputs.data}
                onDone={() => setAdding(false)}
              />
            </div>
          ) : null}
          {outputs.data.items.length === 0 ? (
            <p className="muted">No outputs are recorded yet.</p>
          ) : (
            <ul className="panel output-list" aria-label="Outputs">
              {outputs.data.items.map((output) => (
                <li className="output-list__item" key={output.id}>
                  <div className="output-list__head">
                    <strong>{output.title}</strong>
                    <span className="muted">
                      {OUTPUT_TYPE_LABELS[output.output_type]}
                    </span>
                  </div>
                  {output.description ? (
                    <p className="output-list__description">
                      {output.description}
                    </p>
                  ) : null}
                  <span className="muted output-list__meta">
                    Added by {output.created_by.display_name},{" "}
                    <When value={output.created_at} />
                  </span>
                  {canRequestPublication ? (
                    <div className="output-list__actions">
                      <Button asChild size="sm" variant="secondary">
                        <Link
                          to={
                            "/research-outputs/" +
                            output.id +
                            "/publication-request"
                          }
                        >
                          Request publication
                        </Link>
                      </Button>
                    </div>
                  ) : null}
                  {output.output_type === "SOFTWARE" ? (
                    <GitHubRepositoryPanel me={me} output={output} />
                  ) : null}
                </li>
              ))}
            </ul>
          )}
          <p className="muted output-note">
            Outputs are internal, with the same visibility as this work.
            Publishing one needs a separate approval.
          </p>
        </>
      )}
    </section>
  );
}
