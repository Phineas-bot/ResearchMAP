import { useState } from "react";
import { Link } from "react-router-dom";

import { AdvisoryPanel } from "../../ui/AdvisoryPanel";
import { Button } from "../../ui/Button";
import { Disclosure } from "../../ui/Disclosure";
import { Icon } from "../../ui/Icon";
import { SimilarityBar } from "../../ui/SimilarityBar";
import { ProblemNotice, Skeleton } from "../../ui/States";
import { ExactTime, Rev } from "../../ui/When";
import type { Me } from "../identity/api";
import { RESEARCH_TYPE_LABELS, type ResearchType } from "../proposals/api";
import type {
  CheckMatch,
  CheckReport,
  CheckSummary,
  EvidenceGroup,
} from "./api";
import { useCheckReport, useLatestCheck, useStartCheck } from "./queries";
import {
  type CheckAudience,
  type CheckReference,
  CheckPanel,
  CheckTime,
} from "./RelatedWorkPanel";
import { summaryOf } from "./wording";

/** Matches shown before "Show more"; a check stores at most five. */
const FIRST_MATCHES = 3;

const RESEARCH_TYPE_PHRASES: Record<ResearchType, string> = {
  BSC_PROJECT: "a BSc project",
  MASTERS_THESIS: "a Master's thesis",
  FACULTY_RESEARCH: "faculty research",
};

function useFinishedReport(proposalId: string) {
  const latest = useLatestCheck(proposalId);
  const check = latest.check;
  const report = useCheckReport(
    check?.state === "completed" ? check.version_id : null,
  );
  return { latest, check, report };
}

function Terms({ group }: { group: EvidenceGroup }) {
  return group.shared_terms.length > 0 ? (
    <span>Both mention {group.shared_terms.join(", ")}</span>
  ) : (
    <span className="muted">No shared terms</span>
  );
}

function MatchCard({
  match,
  audience,
  researchType,
}: {
  match: CheckMatch;
  audience: CheckAudience;
  researchType: ResearchType;
}) {
  const href =
    audience === "owner"
      ? `/proposals/${match.proposal_id}/revisions/${match.version_id}`
      : `/review-queue/${match.proposal_id}`;
  const submitted = match.status === "submitted" && match.submitted_at;
  const type = RESEARCH_TYPE_LABELS[match.research_type];
  return (
    <li className="match-card">
      <div className="match-card__head">
        <span className="match-card__rank num" aria-hidden="true">
          {match.ordinal}
        </span>
        <div className="match-card__title">
          <Link to={href} className="match-card__link">
            <span className="visually-hidden">{match.ordinal}.</span>{" "}
            {match.title}
          </Link>
          <span className="match-card__meta">
            {[match.researcher_name, type].filter(Boolean).join(" · ")}
          </span>
        </div>
        <div className="match-card__source">
          <span>
            {submitted ? "Submitted" : "Saved"} <Rev n={match.version_number} />
          </span>
          <span className="muted">
            <ExactTime
              value={
                submitted
                  ? (match.submitted_at ?? match.saved_at)
                  : match.saved_at
              }
            />
          </span>
        </div>
      </div>
      <dl className="evidence">
        <dt>Topic</dt>
        <dd>
          <SimilarityBar value={match.topic.similarity ?? 0} />
          <Terms group={match.topic} />
        </dd>
        <dt>Method</dt>
        <dd>
          {match.method.similarity === null ? (
            <span className="muted">No methodology summary to compare</span>
          ) : (
            <>
              <SimilarityBar value={match.method.similarity} />
              <Terms group={match.method} />
            </>
          )}
        </dd>
        <dt>Technology</dt>
        <dd>
          {match.shared_keywords.length > 0 ? (
            <>
              <span className="muted">Shared keywords</span>
              <ul className="chips" aria-label="Shared keywords">
                {match.shared_keywords.map((keyword) => (
                  <li key={keyword} className="chip">
                    {keyword}
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <span className="muted">No shared keywords</span>
          )}
        </dd>
        <dt>Context</dt>
        <dd>
          {match.same_research_type
            ? `${type}, like this proposal`
            : `${type}; this proposal is ${RESEARCH_TYPE_PHRASES[researchType]}`}
        </dd>
      </dl>
      <div className="match-card__excerpt">
        <span className="match-card__excerpt-label">
          Abstract, <Rev n={match.version_number} />
        </span>
        <p>{match.excerpt}</p>
      </div>
    </li>
  );
}

function ReportSummary({
  me,
  report,
  reference,
  audience,
}: {
  me: Me;
  report: CheckReport;
  reference: CheckReference;
  audience: CheckAudience;
}) {
  const start = useStartCheck(me);
  const newer = report.version_number < reference.number;
  const modelChanged = report.out_of_date && !newer;
  return (
    <>
      <AdvisoryPanel
        title="Related-work check"
        headingLevel={2}
        ranOnRevision={report.version_number}
        currentRevision={reference.number}
        ranAt={
          report.completed_at ? (
            <CheckTime value={report.completed_at} audience={audience} />
          ) : undefined
        }
        outOfDate={
          modelChanged
            ? "Out of date: the model changed after this check ran."
            : undefined
        }
        action={
          <Button
            variant="advisory"
            size="sm"
            disabled={start.isPending}
            onClick={() => start.mutate(reference.id)}
          >
            <Icon name="refresh" size={15} />
            {start.isPending ? (
              "Starting…"
            ) : newer ? (
              <>
                Run again on <Rev n={reference.number} />
              </>
            ) : (
              "Run again"
            )}
          </Button>
        }
      >
        <p className="advisory__lead">{summaryOf(report, report.matches)}</p>
        {report.matches.length > 0 ? (
          <p className="muted">
            The closest{" "}
            {report.matches.length === 1
              ? "one is"
              : `${report.matches.length} are`}{" "}
            listed below, closest first. Similarity runs from 0 to 1 and
            measures closeness of meaning, not copied text. There is no pass
            mark.
          </p>
        ) : null}
      </AdvisoryPanel>
      {start.isError ? (
        <ProblemNotice
          error={start.error}
          fallback="The check couldn't be started. Try again in a moment."
        />
      ) : null}
    </>
  );
}

/** The Evidence tab: the latest check's summary and its matches, closest first. */
export function RelatedWorkEvidence({
  me,
  proposalId,
  reference,
  audience,
  researchType,
}: {
  me: Me;
  proposalId: string;
  reference: CheckReference;
  audience: CheckAudience;
  researchType: ResearchType;
}) {
  const { latest, check, report } = useFinishedReport(proposalId);
  const [showAll, setShowAll] = useState(false);

  if (latest.isPending || (check?.state === "completed" && report.isPending)) {
    return <Skeleton label="Loading the related-work report…" rows={3} />;
  }
  if (report.isError) {
    return (
      <ProblemNotice
        error={report.error}
        fallback="The related-work report couldn't be loaded. Nothing was changed."
        onRetry={() => void report.refetch()}
      />
    );
  }
  if (!report.data) {
    // Not run, running or failed: the panel explains and offers the next step.
    return (
      <div className="evidence-report">
        <CheckPanel
          me={me}
          proposalId={proposalId}
          reference={reference}
          audience={audience}
          headingLevel={2}
        />
      </div>
    );
  }

  const matches = report.data.matches;
  const shown = showAll ? matches : matches.slice(0, FIRST_MATCHES);
  return (
    <div className="evidence-report">
      <ReportSummary
        me={me}
        report={report.data}
        reference={reference}
        audience={audience}
      />
      {matches.length > 0 ? (
        <ol className="match-list" aria-label="Closest proposals">
          {shown.map((match) => (
            <MatchCard
              key={match.version_id}
              match={match}
              audience={audience}
              researchType={researchType}
            />
          ))}
        </ol>
      ) : null}
      {matches.length > shown.length ? (
        <div>
          <Button onClick={() => setShowAll(true)}>
            Show {matches.length - shown.length} more
            <Icon name="chevronDown" size={15} />
          </Button>
        </div>
      ) : null}
    </div>
  );
}

function modelLabel(check: CheckSummary): string {
  const model = check.provenance?.model;
  return model ? (model.name.split("/").pop() ?? model.name) : "";
}

function startedBy(check: CheckSummary, me: Me): string {
  if (check.origin === "submission") return "Automatically at submission";
  if (!check.requested_by) return "Unknown";
  return check.requested_by.id === me.user.id
    ? "You"
    : check.requested_by.display_name;
}

function sameSetup(run: CheckSummary, latest: CheckSummary): boolean {
  return (
    run.provenance?.model.revision === latest.provenance?.model.revision &&
    run.provenance?.ranking_version === latest.provenance?.ranking_version
  );
}

function EarlierRun({
  run,
  latest,
  me,
}: {
  run: CheckSummary;
  latest: CheckSummary;
  me: Me;
}) {
  const details = [
    startedBy(run, me),
    run.state === "completed"
      ? `compared with ${run.provenance?.corpus.size ?? 0} ${
          run.provenance?.corpus.size === 1 ? "proposal" : "proposals"
        }`
      : run.state === "failed"
        ? "couldn't run"
        : "still running",
    run.state === "completed"
      ? sameSetup(run, latest)
        ? "same model and ranking"
        : `${modelLabel(run)}, ${run.provenance?.ranking_version ?? ""}`
      : null,
  ].filter(Boolean);
  return (
    <li className="earlier-run">
      <ExactTime value={run.requested_at} />
      <span className="muted">{details.join(" · ")}</span>
    </li>
  );
}

/** Facts about the latest check: what it compared, with what, and earlier runs. */
export function RelatedWorkAbout({
  me,
  proposalId,
  audience,
}: {
  me: Me;
  proposalId: string;
  audience: CheckAudience;
}) {
  const { report } = useFinishedReport(proposalId);
  const data = report.data;
  const readingGuide = (
    <section className="panel" aria-labelledby="how-to-read">
      <div className="panel__head">
        <h2 id="how-to-read" className="panel__title">
          How to read it
        </h2>
      </div>
      <div className="panel__body evidence-guide">
        <ul>
          <li>
            <strong>Topic</strong> compares titles and abstracts.
          </li>
          <li>
            <strong>Method</strong> compares methodology summaries.
          </li>
          <li>
            <strong>Technology</strong> lists keywords both proposals use.
          </li>
          <li>
            <strong>Context</strong> shows the research type.
          </li>
        </ul>
        <p className="muted">
          The check only compares proposals you can already open.
        </p>
      </div>
    </section>
  );
  if (!data?.provenance) return readingGuide;

  const corpus = data.provenance.corpus;
  const department = corpus.department_name ?? "your department";
  return (
    <>
      <Disclosure
        className="panel about-check"
        summary={
          <span className="about-check__summary">
            <span className="panel__title">About this check</span>
            <span className="about-check__note muted">
              {corpus.size} compared · {data.earlier_runs.length}{" "}
              {data.earlier_runs.length === 1 ? "earlier run" : "earlier runs"}
            </span>
          </span>
        }
      >
        <dl className="facts">
          <dt>Checked</dt>
          <dd>
            <Rev n={data.version_number} />
          </dd>
          <dt>Ran</dt>
          <dd>
            <ExactTime value={data.completed_at ?? data.requested_at} />
          </dd>
          <dt>Compared with</dt>
          <dd>
            {audience === "owner"
              ? `${corpus.size} of your other ${corpus.size === 1 ? "proposal" : "proposals"}`
              : `${corpus.size} submitted ${corpus.size === 1 ? "proposal" : "proposals"} in ${department}`}
            , as of <ExactTime value={data.provenance.started_at} />
          </dd>
          <dt>Started by</dt>
          <dd>{startedBy(data, me)}</dd>
          <dt>Visible to</dt>
          <dd>
            {audience === "owner"
              ? "Only you."
              : `${department} coordinators. The researcher runs their own check, against their own proposals.`}
          </dd>
          <dt>Model</dt>
          <dd>
            {modelLabel(data)}{" "}
            <span className="mono muted">
              {data.provenance.model.revision.slice(0, 7)}
            </span>
          </dd>
          <dt>Ranking</dt>
          <dd>
            {data.provenance.ranking_version === "overlap-ranking-v1"
              ? "Version 1. Topic counts most, then method, then shared keywords."
              : data.provenance.ranking_version}
          </dd>
        </dl>
      </Disclosure>
      {readingGuide}
      <section className="panel" aria-labelledby="earlier-runs">
        <div className="panel__head">
          <h2 id="earlier-runs" className="panel__title">
            Earlier runs
          </h2>
          <span className="panel__note">Kept as they ran</span>
        </div>
        {data.earlier_runs.length > 0 ? (
          <ul className="earlier-runs">
            {data.earlier_runs.map((run) => (
              <EarlierRun key={run.id} run={run} latest={data} me={me} />
            ))}
          </ul>
        ) : (
          <p className="panel__body muted">No earlier runs of this revision.</p>
        )}
      </section>
    </>
  );
}
