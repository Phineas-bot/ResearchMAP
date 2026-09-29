import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field } from "../../ui/Field";
import {
  applyServerErrors,
  type FormField,
  formLevelError,
  summaryItems,
} from "../../ui/forms";
import { Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { When } from "../../ui/When";
import type { Me } from "../identity/api";
import type { ResearchOutput } from "../submissions/api";
import {
  linkRepository,
  type OutputRepositoryLink,
  type RepositoryLink,
  type RepositorySyncStatus,
  repositoryKeys,
  syncRepository,
  unlinkRepository,
} from "./api";
import { useRepositoryLink } from "./queries";

const repositorySchema = z.object({
  repositoryUrl: z
    .string()
    .trim()
    .min(1, "Enter a GitHub repository URL.")
    .url("Enter a full GitHub repository URL.")
    .refine((value) => {
      try {
        const url = new URL(value);
        const parts = url.pathname.split("/").filter(Boolean);
        return (
          url.protocol === "https:" &&
          ["github.com", "www.github.com"].includes(url.hostname) &&
          !url.search &&
          !url.hash &&
          parts.length === 2
        );
      } catch {
        return false;
      }
    }, "Use an https://github.com/owner/repository URL."),
});

type RepositoryValues = z.infer<typeof repositorySchema>;

const FORM_FIELDS: readonly FormField<RepositoryValues>[] = [
  {
    name: "repositoryUrl",
    id: "github-repository-url",
    label: "GitHub repository URL",
    server: "repository_url",
  },
];

const STATUS: Record<
  RepositorySyncStatus,
  { label: string; tone: "neutral" | "success" | "warning" | "danger" }
> = {
  never_synced: { label: "Not synced", tone: "neutral" },
  healthy: { label: "Synced", tone: "success" },
  unavailable: { label: "GitHub unavailable", tone: "warning" },
  authentication_failed: {
    label: "Authentication failed",
    tone: "danger",
  },
  rate_limited: { label: "Rate limited", tone: "warning" },
  not_found: { label: "Repository unavailable", tone: "danger" },
};

function setLink(
  queryClient: ReturnType<typeof useQueryClient>,
  outputId: string,
  link: RepositoryLink | null,
  canManage: boolean,
) {
  queryClient.setQueryData<OutputRepositoryLink>(
    repositoryKeys.output(outputId),
    {
      research_output_id: outputId,
      can_manage: canManage,
      link,
    },
  );
}

function RepositoryLinkForm({
  me,
  outputId,
  onLinked,
}: {
  me: Me;
  outputId: string;
  onLinked: (link: RepositoryLink) => void;
}) {
  const [summaryFocus, setSummaryFocus] = useState(0);
  const [attempt, setAttempt] = useState(() => crypto.randomUUID());
  const form = useForm<RepositoryValues>({
    shouldFocusError: false,
    resolver: zodResolver(repositorySchema),
    defaultValues: { repositoryUrl: "" },
  });
  const mutation = useMutation({
    mutationFn: (values: RepositoryValues) =>
      linkRepository(me.csrf_token, outputId, values.repositoryUrl, attempt),
    onSuccess: (link) => {
      form.reset();
      onLinked(link);
    },
    onError: (error) => {
      setAttempt(crypto.randomUUID());
      if (applyServerErrors(error, form.setError, FORM_FIELDS)) {
        setSummaryFocus((count) => count + 1);
      }
    },
  });
  const submit = form.handleSubmit(
    (values) => mutation.mutate(values),
    () => setSummaryFocus((count) => count + 1),
  );
  const errors = form.formState.errors;

  return (
    <form className="form repository__form" noValidate onSubmit={submit}>
      <ErrorSummary
        action="linking the repository"
        items={summaryItems(errors, FORM_FIELDS)}
        focusKey={summaryFocus}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The repository couldn't be linked. Nothing was changed."
      />
      <Field
        id="github-repository-url"
        label="GitHub repository URL"
        hint="Use the repository's https://github.com/owner/repository address."
        error={errors.repositoryUrl?.message}
      >
        <input
          className="input"
          inputMode="url"
          autoComplete="url"
          {...form.register("repositoryUrl", {
            onChange: () => {
              setAttempt(crypto.randomUUID());
              mutation.reset();
            },
          })}
        />
      </Field>
      <div className="form-actions">
        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          {mutation.isPending ? "Linking…" : "Link repository"}
        </Button>
      </div>
    </form>
  );
}

function SyncNotice({ link }: { link: RepositoryLink }) {
  const status = link.sync.status;
  if (status === "healthy") return null;
  if (status === "never_synced") {
    return (
      <Notice tone="info" title="Repository metadata has not been synced.">
        Sync when GitHub is available. ResearchMAP's core workflow does not
        depend on it.
      </Notice>
    );
  }
  return (
    <Notice tone="warning" title={STATUS[status].label} role="status">
      {link.sync.last_success_at ? (
        <p>
          Showing the metadata from the last successful sync,{" "}
          <When value={link.sync.last_success_at} />. Core research workflows
          remain available.
        </p>
      ) : (
        <p>
          No cached metadata is available yet. Core research workflows remain
          available.
        </p>
      )}
      {link.sync.retry_at ? (
        <p>
          GitHub indicated another sync can be attempted{" "}
          <When value={link.sync.retry_at} />.
        </p>
      ) : null}
    </Notice>
  );
}

function LinkedRepository({
  me,
  outputId,
  link,
  onNotice,
}: {
  me: Me;
  outputId: string;
  link: RepositoryLink;
  onNotice: (message: string) => void;
}) {
  const queryClient = useQueryClient();
  const sync = useMutation({
    mutationFn: () => syncRepository(me.csrf_token, link.id),
    onSuccess: (updated) => {
      setLink(queryClient, outputId, updated, updated.can_manage);
      if (updated.sync.status === "healthy") {
        onNotice("Repository metadata synced.");
      }
    },
  });
  const unlink = useMutation({
    mutationFn: () => unlinkRepository(me.csrf_token, link.id),
    onSuccess: () => {
      setLink(queryClient, outputId, null, true);
      onNotice("Repository unlinked.");
    },
  });
  const status = STATUS[link.sync.status];
  const actionError = sync.error ?? unlink.error;

  return (
    <>
      <div className="repository__head">
        <a href={link.repository_url} target="_blank" rel="noreferrer">
          {link.repository_owner}/{link.repository_name}
        </a>
        <Badge tone={status.tone}>{status.label}</Badge>
      </div>
      <SyncNotice link={link} />
      <ProblemNotice
        error={actionError}
        fallback="The repository action couldn't be completed. Nothing else was changed."
      />
      {link.metadata ? (
        <div className="repository__metadata">
          {link.metadata.description ? (
            <p>{link.metadata.description}</p>
          ) : null}
          <dl className="facts">
            <dt>Visibility</dt>
            <dd>
              {link.metadata.visibility === "private" ? "Private" : "Public"}
            </dd>
            <dt>Default branch</dt>
            <dd className="mono">{link.metadata.default_branch}</dd>
            <dt>Language</dt>
            <dd>{link.metadata.primary_language ?? "Not reported"}</dd>
            <dt>Licence</dt>
            <dd>{link.metadata.license_spdx ?? "Not reported"}</dd>
            <dt>Provider update</dt>
            <dd>
              <When value={link.metadata.provider_updated_at} />
            </dd>
          </dl>
          <p className="muted repository__provenance">
            Cached from GitHub via{" "}
            {link.sync.adapter_version ?? "the repository adapter"}. Repository
            activity is not used to judge academic quality.
          </p>
        </div>
      ) : null}
      {link.can_manage ? (
        <div className="repository__actions">
          <Button
            variant="secondary"
            onClick={() => sync.mutate()}
            disabled={sync.isPending || unlink.isPending}
          >
            {sync.isPending ? "Syncing…" : "Sync metadata"}
          </Button>
          <Button
            variant="danger"
            onClick={() => unlink.mutate()}
            disabled={sync.isPending || unlink.isPending}
          >
            {unlink.isPending ? "Unlinking…" : "Unlink repository"}
          </Button>
        </div>
      ) : null}
    </>
  );
}

export function GitHubRepositoryPanel({
  me,
  output,
}: {
  me: Me;
  output: ResearchOutput;
}) {
  const queryClient = useQueryClient();
  const repository = useRepositoryLink(output.id);
  const [notice, setNotice] = useState<string | null>(null);

  return (
    <section
      className="repository"
      aria-label={`GitHub repository for ${output.title}`}
    >
      <h3 className="repository__title">GitHub repository</h3>
      {repository.isPending ? (
        <Skeleton label="Loading GitHub repository…" rows={1} variant="text" />
      ) : repository.isError ? (
        <ProblemNotice
          error={repository.error}
          fallback="The repository link couldn't be loaded."
          onRetry={() => void repository.refetch()}
        />
      ) : (
        <>
          {notice ? (
            <Notice tone="success" title={notice} role="status" />
          ) : null}
          {repository.data.link ? (
            <LinkedRepository
              me={me}
              outputId={output.id}
              link={repository.data.link}
              onNotice={setNotice}
            />
          ) : (
            <>
              <p className="muted">
                No GitHub repository is linked. Repository details are visible
                to everyone who can view this ResearchWork.
              </p>
              {repository.data.can_manage ? (
                <RepositoryLinkForm
                  me={me}
                  outputId={output.id}
                  onLinked={(link) => {
                    setLink(queryClient, output.id, link, link.can_manage);
                    setNotice(
                      "Repository linked. Sync it to retrieve metadata.",
                    );
                  }}
                />
              ) : null}
            </>
          )}
        </>
      )}
    </section>
  );
}
