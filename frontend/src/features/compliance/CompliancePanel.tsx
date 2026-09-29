import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { Notice, Skeleton } from "../../ui/States";
import type { Me } from "../identity/api";
import {
  complianceKeys,
  getCompliance,
  requestCompliance,
  retryCompliance,
  type ComplianceRun,
} from "./api";

export function CompliancePanel({
  me,
  versionId,
  submitted,
  participant,
}: {
  me: Me;
  versionId: string;
  submitted: boolean;
  participant: boolean;
}) {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: complianceKeys.list(versionId),
    queryFn: ({ signal }) => getCompliance(versionId, signal),
    retry: false,
    refetchInterval: (q) =>
      q.state.data?.items.some(
        (r) => r.status === "QUEUED" || r.status === "PROCESSING",
      )
        ? 5000
        : false,
  });
  const refresh = async () =>
    client.invalidateQueries({ queryKey: complianceKeys.list(versionId) });
  const request = useMutation({
    mutationFn: () => requestCompliance(me.csrf_token, versionId),
    onSuccess: refresh,
  });
  if (query.isPending)
    return <Skeleton label="Loading compliance evidence…" rows={1} />;
  if (query.isError)
    return (
      <Notice
        tone="warning"
        title="Compliance evidence could not be loaded."
        actions={
          <Button onClick={() => void query.refetch()}>Try again</Button>
        }
      />
    );
  if (query.data.items.length === 0)
    return (
      <Notice
        tone="info"
        title="No compliance report yet."
        actions={
          !submitted && participant ? (
            <Button
              variant="advisory"
              onClick={() => request.mutate()}
              disabled={request.isPending}
            >
              Run pre-submission check
            </Button>
          ) : undefined
        }
      >
        Checks are advisory and never assign a grade or make an academic
        decision.
      </Notice>
    );
  return (
    <div className="compliance-reports" aria-label="Compliance reports">
      {query.data.items.map((run) => (
        <Report key={run.id} run={run} me={me} refresh={refresh} />
      ))}
    </div>
  );
}

function Report({
  run,
  me,
  refresh,
}: {
  run: ComplianceRun;
  me: Me;
  refresh: () => Promise<unknown>;
}) {
  const retry = useMutation({
    mutationFn: () => retryCompliance(me.csrf_token, run.id),
    onSuccess: refresh,
  });
  const tone =
    run.status === "COMPLETE"
      ? "success"
      : run.status === "FAILED"
        ? "danger"
        : "attention";
  return (
    <section className="compliance-report">
      <div className="compliance-report__heading">
        <strong>
          {run.run_kind === "PRE_SUBMISSION"
            ? "Pre-submission check"
            : "Submitted-version check"}
        </strong>
        <Badge tone={tone}>{run.status.replaceAll("_", " ")}</Badge>
      </div>
      <p className="muted">
        Advisory evidence only — no overall grade or authoritative compliance
        decision is calculated.
      </p>
      {run.status === "NO_APPLICABLE_STANDARD" ? (
        <Notice tone="info" title="No applicable standard">
          No activation covered this version's binding time.
        </Notice>
      ) : null}
      {run.failure ? (
        <Notice
          tone="warning"
          title={run.failure.message}
          actions={
            run.can_retry ? (
              <Button
                variant="advisory"
                onClick={() => retry.mutate()}
                disabled={retry.isPending}
              >
                Retry check
              </Button>
            ) : undefined
          }
        />
      ) : null}
      <ol>
        {run.findings.map((finding) => (
          <li key={finding.rule_id}>
            <span>
              <strong>{finding.title}</strong>
              {finding.advisory_evidence ? (
                <span className="muted"> · unverified structure evidence</span>
              ) : null}
            </span>
            <Badge
              tone={
                finding.outcome === "PASS"
                  ? "success"
                  : finding.outcome === "FAIL"
                    ? "danger"
                    : "neutral"
              }
            >
              {finding.outcome.replaceAll("_", " ")}
            </Badge>
          </li>
        ))}
      </ol>
    </section>
  );
}
