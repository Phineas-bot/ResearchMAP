import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { Button } from "../../ui/Button";
import { ProblemNotice } from "../../ui/States";
import { useSession } from "../identity/session";
import { assistanceKeys, requestRelatedWorkAssistance } from "./api";
import { AssistanceReportPanel } from "./AssistancePanel";
import { useAssistanceStatus, useRelatedWorkAssistance } from "./queries";

/**
 * A private AI explanation of how two works the person can see relate (RM-081). Only
 * the person who asked sees it; it records no relationship.
 */
export function RelatedWorkExplanation({
  workId,
  relatedWorkId,
  relatedTitle,
}: {
  workId: string;
  relatedWorkId: string;
  relatedTitle: string;
}) {
  const queryClient = useQueryClient();
  const attempt = useRef<string | null>(null);
  const session = useSession();
  const status = useAssistanceStatus();
  const enabled = status.data !== undefined && status.data.state !== "disabled";
  const reports = useRelatedWorkAssistance(workId, enabled);
  const request = useMutation({
    mutationFn: () => {
      attempt.current ??= crypto.randomUUID();
      return requestRelatedWorkAssistance(
        session.data?.csrf_token ?? "",
        workId,
        relatedWorkId,
        attempt.current,
      );
    },
    onSuccess: () => {
      attempt.current = null;
      void queryClient.invalidateQueries({
        queryKey: assistanceKeys.related(workId),
      });
    },
    onError: () => {
      attempt.current = null;
    },
  });

  if (!enabled || !session.data) return null;
  const latest = reports.data?.items.find(
    (report) => report.related_work?.id === relatedWorkId,
  );
  return (
    <div className="version-assistance">
      {latest ? (
        <AssistanceReportPanel report={latest} />
      ) : (
        <span className="version-assistance__actions">
          <Button
            size="sm"
            variant="ghost"
            disabled={request.isPending || reports.isPending}
            onClick={() => request.mutate()}
          >
            Explain relationship{" "}
            <span className="visually-hidden">with {relatedTitle}</span>
          </Button>
          <span className="muted">
            Optional AI assistance, visible only to you.
          </span>
        </span>
      )}
      <ProblemNotice
        error={request.error ?? (reports.isError ? reports.error : null)}
        fallback="The explanation couldn't be requested. Try again later."
      />
    </div>
  );
}
