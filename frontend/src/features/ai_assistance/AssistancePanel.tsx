import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { AdvisoryPanel } from "../../ui/AdvisoryPanel";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { Disclosure } from "../../ui/Disclosure";
import { Notice, ProblemNotice } from "../../ui/States";
import { When } from "../../ui/When";
import type { Me } from "../identity/api";
import { useProcessing } from "../submissions/queries";
import {
  type AssistanceReport,
  assistanceKeys,
  type Claim,
  type Evidence,
  requestVersionAssistance,
  type VersionTask,
} from "./api";
import {
  claimLabel,
  DISCLAIMER,
  STATUS,
  staleText,
  TASK_TITLES,
  UNSUPPORTED,
  unavailableText,
} from "./labels";
import { useAssistanceStatus, useVersionAssistance } from "./queries";

/** Design rule 3: version identifiers in monospace; screen readers hear "version 2". */
export function Version({ n }: { n: number }) {
  return (
    <span className="rev">
      <span className="mono" aria-hidden="true">
        v{n}
      </span>
      <span className="visually-hidden">version {n}</span>
    </span>
  );
}

function where(evidence: Evidence) {
  const page =
    evidence.page_number === null ? null : `page ${evidence.page_number}, `;
  return (
    <>
      <Version n={evidence.version_number} />, {page}characters{" "}
      {evidence.start_offset.toLocaleString("en-GB")}–
      {evidence.end_offset.toLocaleString("en-GB")}
    </>
  );
}

function ClaimItem({ claim }: { claim: Claim }) {
  const label = claimLabel(claim);
  const supported = claim.support === "SUPPORTED";
  return (
    <li className="assistance-claim">
      <span className="assistance-claim__head">
        {label ? <strong>{label}</strong> : null}
        {claim.research_area ? (
          <strong>{claim.research_area.name}</strong>
        ) : claim.kind === "RESEARCH_AREA" ? (
          <strong>{claim.text}</strong>
        ) : null}
        <Badge tone={supported ? "neutral" : "warning"}>
          {supported ? "Cited" : "Unsupported"}
        </Badge>
        {claim.kind === "RESEARCH_AREA" && !claim.research_area ? (
          <span className="muted">Not in the research-area taxonomy</span>
        ) : null}
      </span>
      {claim.kind === "RESEARCH_AREA" ? null : claim.keywords ? (
        <p className="assistance-claim__text">{claim.keywords.join(", ")}</p>
      ) : claim.text ? (
        <p className="assistance-claim__text">{claim.text}</p>
      ) : null}
      {claim.unsupported_reason ? (
        <span className="muted">{UNSUPPORTED[claim.unsupported_reason]}</span>
      ) : null}
      {claim.evidence.length > 0 ? (
        <ul className="assistance-evidence" aria-label="Cited passages">
          {claim.evidence.map((item) => (
            <li
              key={`${item.reference}-${item.start_offset}`}
              className="assistance-evidence__item"
            >
              <span className="muted">From {where(item)}</span>
              <blockquote className="timeline__quote assistance-evidence__excerpt">
                {item.excerpt}
              </blockquote>
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  );
}

/** One advisory report, with what produced it and its recorded limitations. */
export function AssistanceReportPanel({
  report,
}: {
  report: AssistanceReport;
}) {
  const status = STATUS[report.status];
  const stale = staleText(report.stale_reasons);
  return (
    <AdvisoryPanel
      title={TASK_TITLES[report.task]}
      provenance={
        <>
          {report.task === "RELATED_WORK" ? "From " : "On "}
          <Version n={report.version_number} />
          {report.compared_version_number !== null ? (
            <>
              {" "}
              compared with <Version n={report.compared_version_number} />
            </>
          ) : null}{" "}
          · <When value={report.completed_at ?? report.requested_at} />
        </>
      }
      outOfDate={stale}
      disclaimer={DISCLAIMER}
    >
      <p className="assistance-report__status" aria-live="polite">
        <Badge tone={status.tone}>{status.label}</Badge>
        <span className="muted">
          Requested by {report.requested_by.display_name}
        </span>
      </p>
      {report.status === "QUEUED" ? (
        <p className="muted">This updates automatically.</p>
      ) : null}
      {report.status === "UNAVAILABLE" ? (
        <p>
          {unavailableText(report.unavailable_reason)} You can continue without
          it.
        </p>
      ) : null}
      {report.status === "NO_CHANGES" ? (
        <p>The processed text of both versions is identical.</p>
      ) : null}
      {report.claims.length > 0 ? (
        <ol className="assistance-claims" aria-label="Suggestions">
          {report.claims.map((claim, index) => (
            <ClaimItem key={index} claim={claim} />
          ))}
        </ol>
      ) : null}
      {report.provenance || report.limitations.length > 0 ? (
        <Disclosure summary="About this assistance">
          {report.provenance ? (
            <dl className="facts">
              <dt>Model</dt>
              <dd>
                {report.provenance.model}{" "}
                <span className="mono">{report.provenance.model_revision}</span>{" "}
                (
                {report.provenance.provider_locality === "local"
                  ? "runs on institutional infrastructure"
                  : "external provider"}
                )
              </dd>
              <dt>Instructions</dt>
              <dd>
                <span className="mono">
                  {report.provenance.prompt_template_id}
                </span>{" "}
                version {report.provenance.prompt_template_version}
              </dd>
              <dt>Policy</dt>
              <dd>
                <span className="mono">{report.provenance.policy_version}</span>
              </dd>
              {report.passages ? (
                <>
                  <dt>Passages read</dt>
                  <dd>
                    {report.passages.used.toLocaleString("en-GB")} of{" "}
                    {report.passages.total.toLocaleString("en-GB")}
                  </dd>
                </>
              ) : null}
            </dl>
          ) : null}
          {report.limitations.length > 0 ? (
            <ul className="assistance-limitations" aria-label="Limitations">
              {report.limitations.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          ) : null}
        </Disclosure>
      ) : null}
    </AdvisoryPanel>
  );
}

const ACTIONS: {
  task: Exclude<VersionTask, "VERSION_CHANGES">;
  label: string;
}[] = [
  { task: "SUMMARY", label: "Summarise" },
  { task: "METADATA", label: "Suggest metadata" },
  { task: "RESEARCH_AREAS", label: "Suggest research areas" },
];

/**
 * Optional AI assistance on one exact version (RM-081). Anyone who may read the version
 * may ask, and sees the result; nothing here changes a record.
 */
export function AssistancePanel({
  me,
  versionId,
  versionNumber,
  earlier,
}: {
  me: Me;
  versionId: string;
  versionNumber: number;
  /** The nearest older clean version, for a summary of changes. */
  earlier: { id: string; versionNumber: number } | null;
}) {
  const queryClient = useQueryClient();
  const attempt = useRef<string | null>(null);
  const status = useAssistanceStatus();
  const enabled = status.data !== undefined && status.data.state !== "disabled";
  const processing = useProcessing(versionId, enabled);
  const ready = processing.data?.current?.status === "COMPLETE";
  const reports = useVersionAssistance(versionId, enabled && ready);
  const request = useMutation({
    mutationFn: ({
      task,
      compared,
    }: {
      task: VersionTask;
      compared: string | null;
    }) => {
      attempt.current ??= crypto.randomUUID();
      return requestVersionAssistance(
        me.csrf_token,
        versionId,
        task,
        compared,
        attempt.current,
      );
    },
    onSuccess: () => {
      attempt.current = null;
      void queryClient.invalidateQueries({
        queryKey: assistanceKeys.version(versionId),
      });
    },
    onError: () => {
      attempt.current = null;
    },
  });

  if (status.isPending) return null;
  if (status.isError) {
    return (
      <span className="trail__meta">
        AI assistance is temporarily unavailable. You can continue without it.
      </span>
    );
  }
  if (status.data.state === "disabled") {
    return (
      <span className="trail__meta">
        AI assistance is turned off. You can still review and validate metadata
        by hand.
      </span>
    );
  }
  if (!ready) {
    return processing.isPending ? null : (
      <span className="trail__meta">
        AI assistance becomes available once this version's text is ready.
      </span>
    );
  }
  if (reports.isPending) {
    return <span className="trail__meta">Loading AI assistance…</span>;
  }
  if (reports.isError) {
    return (
      <span className="trail__meta">
        AI assistance couldn't be loaded.{" "}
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

  return (
    <div className="version-assistance">
      <div
        className="version-assistance__actions"
        role="group"
        aria-label={`AI assistance for version ${versionNumber}`}
      >
        {ACTIONS.map((action) => (
          <Button
            key={action.task}
            size="sm"
            variant="ghost"
            disabled={request.isPending}
            onClick={() =>
              request.mutate({ task: action.task, compared: null })
            }
          >
            {action.label}
          </Button>
        ))}
        {earlier ? (
          <Button
            size="sm"
            variant="ghost"
            disabled={request.isPending}
            onClick={() =>
              request.mutate({ task: "VERSION_CHANGES", compared: earlier.id })
            }
          >
            Summarise changes since v{earlier.versionNumber}
          </Button>
        ) : null}
      </div>
      <span className="trail__meta">
        Optional AI assistance, linked to passages of this version. Everyone who
        can read this version sees it.
      </span>
      {status.data.state === "unavailable" ? (
        <Notice tone="warning" title="The AI model isn't available right now">
          New requests may not produce assistance until it recovers. Nothing
          else depends on it.
        </Notice>
      ) : null}
      <ProblemNotice
        error={request.error}
        fallback="AI assistance couldn't be requested. Try again later."
      />
      {reports.data.items.map((report) => (
        <AssistanceReportPanel key={report.id} report={report} />
      ))}
    </div>
  );
}
