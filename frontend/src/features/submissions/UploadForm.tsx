import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useRef, useState } from "react";

import { isApiProblemError } from "../../api/client";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field } from "../../ui/Field";
import { formLevelError, serverFieldErrors } from "../../ui/forms";
import { ProblemNotice } from "../../ui/States";
import type { Me } from "../identity/api";
import {
  type FileKind,
  type Submission,
  type SubmissionList,
  submissionKeys,
  uploadVersion,
} from "./api";

const EXTENSIONS: Record<FileKind, string> = { pdf: ".pdf", docx: ".docx" };
const NAMES: Record<FileKind, string> = { pdf: "PDF", docx: "Word (.docx)" };

function megabytes(bytes: number): string {
  return (bytes / (1024 * 1024)).toLocaleString("en-GB", {
    maximumFractionDigits: 1,
  });
}

/** "PDF or Word (.docx)", from the kinds this deployment accepts. */
function kinds(policy: SubmissionList["upload_policy"]): string {
  return policy.allowed_types.map((kind) => NAMES[kind]).join(" or ");
}

/** What is wrong with the chosen file before anything is sent, if anything. */
function fileProblem(
  file: File | null,
  policy: SubmissionList["upload_policy"],
): string | null {
  if (!file) return "Choose a file to upload.";
  const name = file.name.toLowerCase();
  if (name.endsWith(".docx") && !policy.allowed_types.includes("docx")) {
    return "Word documents are no longer accepted. Save your document as a PDF (in Word: File, Save As, PDF), then upload the PDF.";
  }
  if (!policy.allowed_types.some((kind) => name.endsWith(EXTENSIONS[kind]))) {
    return `Choose a ${kinds(policy)} file.`;
  }
  if (file.size === 0) return "This file is empty. Choose the file again.";
  if (file.size > policy.max_bytes) {
    return `This file is larger than ${megabytes(policy.max_bytes)} MB. Upload a smaller file.`;
  }
  return null;
}

/**
 * Uploads one file as the next version of a submission. Each upload becomes a new,
 * unchangeable version; the key makes a retry after a lost response safe.
 */
export function UploadForm({
  me,
  workId,
  submission,
  policy,
  onDone,
}: {
  me: Me;
  workId: string;
  submission: Submission;
  policy: SubmissionList["upload_policy"];
  onDone: () => void;
}) {
  const fileId = useId();
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [clientProblem, setClientProblem] = useState<string | null>(null);
  const [focusKey, setFocusKey] = useState(0);
  const attempt = useRef<string | null>(null);

  const mutation = useMutation({
    mutationFn: (chosen: File) => {
      attempt.current ??= crypto.randomUUID();
      return uploadVersion(me.csrf_token, submission.id, {
        file: chosen,
        idempotencyKey: attempt.current,
      });
    },
    onSuccess: () => {
      attempt.current = null;
      void queryClient.invalidateQueries({
        queryKey: submissionKeys.submissions(workId),
      });
      onDone();
    },
    onError: (error) => {
      if (!isApiProblemError(error)) return;
      attempt.current = null;
      if (serverFieldErrors(error).length > 0)
        setFocusKey((count) => count + 1);
    },
  });

  const serverProblem = serverFieldErrors(mutation.error).find(
    (item) => item.field === "file",
  )?.message;
  const problem = clientProblem ?? serverProblem ?? null;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const found = fileProblem(file, policy);
    setClientProblem(found);
    if (found || !file) {
      setFocusKey((count) => count + 1);
      return;
    }
    mutation.mutate(file);
  }

  return (
    <form className="form upload-form" noValidate onSubmit={submit}>
      <h3 className="upload-form__title">
        Upload a version of the {submission.requirement.label.toLowerCase()}
      </h3>
      <ErrorSummary
        action="uploading the file"
        items={
          problem ? [{ fieldId: fileId, label: "File", message: problem }] : []
        }
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The file couldn't be uploaded. Nothing was saved."
      />
      <Field
        id={fileId}
        label="File"
        hint={`${kinds(policy)}, up to ${megabytes(policy.max_bytes)} MB. Each upload becomes a new version; earlier versions stay unchanged.`}
        error={problem ?? undefined}
      >
        <input
          className="file-input"
          type="file"
          accept={policy.allowed_types
            .map((kind) => EXTENSIONS[kind])
            .join(",")}
          disabled={mutation.isPending}
          onChange={(event) => {
            setFile(event.target.files?.[0] ?? null);
            attempt.current = null;
            setClientProblem(null);
            mutation.reset();
          }}
        />
      </Field>
      {mutation.isPending ? (
        <p className="muted upload-form__status" role="status">
          Uploading {file?.name}…
        </p>
      ) : null}
      <div className="form-actions">
        <Button
          variant="secondary"
          onClick={onDone}
          disabled={mutation.isPending}
        >
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          {mutation.isPending ? "Uploading…" : "Upload version"}
        </Button>
      </div>
    </form>
  );
}
