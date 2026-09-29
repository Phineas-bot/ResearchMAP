import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { ProblemNotice } from "../../ui/States";
import { useSession } from "../identity/session";
import {
  type ProcessingRun,
  type ProcessingStatus,
  retryProcessing,
  submissionKeys,
} from "./api";
import { useProcessing } from "./queries";

const PRESENTATION: Record<
  ProcessingStatus,
  { label: string; tone: "info" | "success" | "warning" | "danger" }
> = {
  QUEUED: { label: "Processing queued", tone: "info" },
  PROCESSING: { label: "Processing", tone: "info" },
  RETRYING: { label: "Retrying processing", tone: "info" },
  COMPLETE: { label: "Text ready", tone: "success" },
  PARTIAL: { label: "Partially processed", tone: "warning" },
  FAILED: { label: "Processing failed", tone: "danger" },
};

function note(run: ProcessingRun): string {
  if (run.failure) return run.failure.message;
  if (run.status === "COMPLETE") {
    const chunks = run.artifacts.chunk_count ?? 0;
    return (
      chunks.toLocaleString("en-GB") +
      " traceable text " +
      (chunks === 1 ? "chunk" : "chunks") +
      " ready for analysis."
    );
  }
  if (run.status === "PARTIAL") {
    return "Partial text remains inspectable but is not used for search or analysis.";
  }
  return "The clean file is being converted into traceable text. This updates automatically.";
}

export function ProcessingState({ versionId }: { versionId: string }) {
  const processing = useProcessing(versionId);
  const session = useSession();
  const queryClient = useQueryClient();
  const attempt = useRef<string | null>(null);
  const mutation = useMutation({
    mutationFn: (runId: string) => {
      if (!session.data) throw new Error("A signed-in session is required.");
      attempt.current ??= crypto.randomUUID();
      return retryProcessing(session.data.csrf_token, runId, attempt.current);
    },
    onSuccess: () => {
      attempt.current = null;
      void queryClient.invalidateQueries({
        queryKey: submissionKeys.processing(versionId),
      });
    },
    onError: () => {
      attempt.current = null;
    },
  });

  if (processing.isPending) {
    return <span className="trail__meta">Loading processing status...</span>;
  }
  if (processing.isError) {
    return (
      <span className="trail__meta">
        Processing status is temporarily unavailable.{" "}
        <button
          type="button"
          className="link-button"
          onClick={() => void processing.refetch()}
        >
          Try again
        </button>
      </span>
    );
  }
  const run = processing.data.current;
  if (!run) {
    return (
      <span className="trail__meta" aria-live="polite">
        Processing will begin shortly.
      </span>
    );
  }
  const presentation = PRESENTATION[run.status];
  return (
    <span className="version-processing" aria-live="polite">
      <span className="version-processing__line">
        <Badge tone={presentation.tone}>{presentation.label}</Badge>
        {run.can_retry ? (
          <Button
            size="sm"
            variant="ghost"
            disabled={mutation.isPending}
            onClick={() => mutation.mutate(run.id)}
          >
            {mutation.isPending ? "Queuing retry..." : "Retry processing"}
          </Button>
        ) : null}
      </span>
      <span className="trail__meta">{note(run)}</span>
      <ProblemNotice
        error={mutation.error}
        fallback="Processing could not be retried. Try again later."
      />
    </span>
  );
}
