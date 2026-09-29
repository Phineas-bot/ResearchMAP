import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { AdvisoryPanel } from "../../ui/AdvisoryPanel";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { ProblemNotice } from "../../ui/States";
import { When } from "../../ui/When";
import type { Me } from "../identity/api";
import {
  type ComplianceRun,
  complianceKeys,
  type Finding,
  getCompliance,
  requestCompliance,
  retryCompliance,
} from "./api";
import {
  actualText,
  expectedText,
  locationText,
  OUTCOME,
  SEVERITY,
  STATUS,
} from "./labels";

const DISCLAIMER =
  "Checks the document against the faculty standard. It gives no grade and makes no academic decision.";

/** Design rule 3: version identifiers in monospace; screen readers hear "version 2". */
function Version({ n }: { n: number }) {
  return (
    <span className="rev">
      <span className="mono" aria-hidden="true">
        v{n}
      </span>
      <span className="visually-hidden">version {n}</span>
    </span>
  );
}

function FindingItem({ finding }: { finding: Finding }) {
  const outcome = OUTCOME[finding.outcome];
  const location = locationText(finding);
  return (
    <li className="compliance-finding">
      <span className="compliance-finding__head">
        <strong>{finding.title}</strong>
        <Badge tone={outcome.tone}>{outcome.label}</Badge>
        <span className="muted">{SEVERITY[finding.severity]}</span>
      </span>
      <dl className="facts compliance-finding__facts">
        <dt>Expected</dt>
        <dd>{expectedText(finding.rule_type, finding.expected_value)}</dd>
        <dt>Found</dt>
        <dd>{actualText(finding)}</dd>
        {location ? (
          <>
            <dt>Where</dt>
            <dd>{location}</dd>
          </>
        ) : null}
      </dl>
      {finding.advisory_evidence ? (
        <span className="muted compliance-finding__note">
          Based on unverified section and reference extraction.
        </span>
      ) : null}
    </li>
  );
}

function Report({
  me,
  run,
  versionNumber,
}: {
  me: Me;
  run: ComplianceRun;
  versionNumber: number;
}) {
  const queryClient = useQueryClient();
  const attempt = useRef<string | null>(null);
  const retry = useMutation({
    mutationFn: () => {
      attempt.current ??= crypto.randomUUID();
      return retryCompliance(me.csrf_token, run.id, attempt.current);
    },
    onSuccess: () => {
      attempt.current = null;
      void queryClient.invalidateQueries({
        queryKey: complianceKeys.list(run.submission_version_id),
      });
    },
    onError: () => {
      attempt.current = null;
    },
  });
  const status = STATUS[run.status];
  const pending = run.status === "QUEUED" || run.status === "PROCESSING";

  return (
    <AdvisoryPanel
      title={
        run.run_kind === "PRE_SUBMISSION"
          ? "Pre-submission check"
          : "Compliance check"
      }
      provenance={
        <>
          On <Version n={versionNumber} />
          {run.completed_at ? (
            <>
              {" "}
              · <When value={run.completed_at} />
            </>
          ) : null}
        </>
      }
      disclaimer={DISCLAIMER}
      action={
        run.can_retry ? (
          <Button
            variant="advisory"
            disabled={retry.isPending}
            onClick={() => retry.mutate()}
          >
            {retry.isPending ? "Queuing retry…" : "Retry check"}
          </Button>
        ) : null
      }
    >
      <p className="compliance-report__status" aria-live="polite">
        <Badge tone={status.tone}>{status.label}</Badge>
        <span className="muted">
          {run.run_kind === "PRE_SUBMISSION"
            ? "Standard in force when requested, "
            : "Standard in force at submission, "}
          <When value={run.binding_time} />
        </span>
      </p>
      {run.status === "NO_APPLICABLE_STANDARD" ? (
        <p>
          No faculty standard was active for this requirement at that time, so
          nothing was checked.
        </p>
      ) : null}
      {run.failure ? <p>{run.failure.message}</p> : null}
      {pending ? <p className="muted">This updates automatically.</p> : null}
      {run.findings.length > 0 ? (
        <ol className="compliance-findings" aria-label="Rules checked">
          {run.findings.map((finding) => (
            <FindingItem key={finding.ordinal} finding={finding} />
          ))}
        </ol>
      ) : null}
      <ProblemNotice
        error={retry.error}
        fallback="The check couldn't be retried. Try again later."
      />
    </AdvisoryPanel>
  );
}

/**
 * Compliance evidence for one exact version. Researchers may check an unsubmitted
 * version; a submitted one is checked automatically once its text is ready.
 */
export function CompliancePanel({
  me,
  versionId,
  versionNumber,
  submitted,
  participant,
}: {
  me: Me;
  versionId: string;
  versionNumber: number;
  submitted: boolean;
  participant: boolean;
}) {
  const queryClient = useQueryClient();
  const attempt = useRef<string | null>(null);
  const reports = useQuery({
    queryKey: complianceKeys.list(versionId),
    queryFn: ({ signal }) => getCompliance(versionId, signal),
    refetchInterval: (query) =>
      query.state.data?.items.some(
        (run) => run.status === "QUEUED" || run.status === "PROCESSING",
      )
        ? 5000
        : false,
  });
  const request = useMutation({
    mutationFn: () => {
      attempt.current ??= crypto.randomUUID();
      return requestCompliance(me.csrf_token, versionId, attempt.current);
    },
    onSuccess: () => {
      attempt.current = null;
      void queryClient.invalidateQueries({
        queryKey: complianceKeys.list(versionId),
      });
    },
    onError: () => {
      attempt.current = null;
    },
  });

  if (reports.isPending) {
    return <span className="trail__meta">Loading compliance checks…</span>;
  }
  if (reports.isError) {
    return (
      <span className="trail__meta">
        Compliance checks are temporarily unavailable.{" "}
        <button
          type="button"
          className="link-button"
          onClick={() => void reports.refetch()}
        >
          Try again
        </button>
      </span>
    );
  }
  const runs = reports.data.items;
  if (runs.length === 0) {
    if (submitted) {
      return (
        <span className="trail__meta">
          The compliance check starts once the text is ready.
        </span>
      );
    }
    if (!participant) return null;
    return (
      <span className="version-compliance">
        <span className="version-compliance__line">
          <Button
            size="sm"
            variant="ghost"
            disabled={request.isPending}
            onClick={() => request.mutate()}
          >
            {request.isPending ? "Requesting…" : "Run pre-submission check"}
          </Button>
          <span className="trail__meta">
            Checks this version against the faculty standard before you submit.
          </span>
        </span>
        <ProblemNotice
          error={request.error}
          fallback="The check couldn't be requested. Try again later."
        />
      </span>
    );
  }
  return (
    <div className="version-compliance">
      {runs.map((run) => (
        <Report key={run.id} me={me} run={run} versionNumber={versionNumber} />
      ))}
    </div>
  );
}
