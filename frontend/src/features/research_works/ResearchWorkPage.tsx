import { useId } from "react";
import { Link, useParams } from "react-router-dom";

import { isApiProblemError } from "../../api/client";
import { StatusBadge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { Icon } from "../../ui/Icon";
import { PageHeader } from "../../ui/PageHeader";
import { StageTracker, type TrackerStage } from "../../ui/StageTracker";
import { Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { Timeline, type TimelineEntry } from "../../ui/Timeline";
import { ExactTime, Rev, When } from "../../ui/When";
import type { Me } from "../identity/api";
import { RESEARCH_TYPE_LABELS } from "../proposals/api";
import { semesterLabel } from "../semesters/api";
import { roleLabel } from "../proposals/roles";
import type { ResearchWork, Workflow } from "./api";
import { ClassificationSection } from "./ClassificationSection";
import { RESPONSIBLE_CAPTION, visibilityOf } from "./labels";
import { NextStepPanel } from "./NextStepPanel";
import { useResearchWork, useWorkflow } from "./queries";
import { MetadataSection } from "../metadata_validation/MetadataSection";
import { DeliverablesSection } from "../submissions/DeliverablesSection";
import { OutputsSection } from "../submissions/OutputsSection";
import { TeamPanel } from "./TeamPanel";

function trackerStages(workflow: Workflow): TrackerStage[] {
  return workflow.stages.map((stage) => ({
    key: stage.code,
    label: stage.name,
    state: stage.state,
    caption:
      stage.state === "skipped" ? (
        "Not needed"
      ) : stage.entered_at && stage.state === "current" ? (
        <>
          Since <When value={stage.entered_at} />
        </>
      ) : stage.entered_at ? (
        <When value={stage.entered_at} />
      ) : stage.responsible ? (
        RESPONSIBLE_CAPTION[stage.responsible]
      ) : undefined,
  }));
}

function historyEntries(workflow: Workflow): TimelineEntry[] {
  return workflow.history.map((entry) => ({
    key: entry.id,
    tone: entry.action === null ? "neutral" : "accent",
    title: entry.action ? entry.action.label : "Workflow started",
    meta: (
      <>
        {entry.action ? "Moved to" : "Started at"} {entry.to_stage.name} ·{" "}
        {entry.actor.display_name}
        {entry.actor_role ? `, ${roleLabel(entry.actor_role)}` : ""} ·{" "}
        <ExactTime value={entry.occurred_at} />
      </>
    ),
    quote: entry.comment,
  }));
}

function About({ work, workflow }: { work: ResearchWork; workflow: Workflow }) {
  const titleId = useId();
  return (
    <section className="panel" aria-labelledby={titleId}>
      <div className="panel__head">
        <h2 id={titleId} className="panel__title">
          About this work
        </h2>
      </div>
      <div className="panel__body">
        <dl className="facts">
          <dt>Researcher</dt>
          <dd>{work.owner.display_name}</dd>
          <dt>Department</dt>
          <dd>{work.department.name}</dd>
          <dt>Semester</dt>
          <dd>
            {work.semester ? (
              semesterLabel(work.semester)
            ) : (
              <span className="muted">No semester</span>
            )}
          </dd>
          {work.proposal_version_number === null ? (
            <>
              <dt>Origin</dt>
              <dd>
                Imported from a validated historical batch, without a proposal
              </dd>
            </>
          ) : (
            <>
              <dt>Approved from</dt>
              <dd>
                <Rev n={work.proposal_version_number} /> of the proposal
              </dd>
            </>
          )}
          <dt>{work.origin === "IMPORT" ? "Imported" : "Started"}</dt>
          <dd>
            <ExactTime value={work.created_at} />
          </dd>
          <dt>Workflow</dt>
          <dd>
            {workflow.template.name}, version {workflow.template.version}
          </dd>
          <dt>Policy</dt>
          <dd className="mono">{workflow.template.policy_version}</dd>
        </dl>
      </div>
    </section>
  );
}

/** Missing and hidden work look the same, so nothing leaks. */
function Unavailable({ error }: { error: unknown }) {
  return (
    <div className="page">
      <PageHeader
        breadcrumb={[{ label: "Dashboard", to: "/workspace" }]}
        title="Research work unavailable"
      />
      {isApiProblemError(error) && error.code === "not_found" ? (
        <Notice tone="warning" role="alert" title="Research work not found.">
          It may not exist, or it is not available to your active role.
        </Notice>
      ) : (
        <ProblemNotice
          variant="page"
          error={error}
          title="The research work couldn't be loaded"
          fallback="Check your connection, then try again."
        />
      )}
    </div>
  );
}

function proposalLink(work: ResearchWork): string | null {
  if (work.proposal_id === null) return null;
  if (work.audience === "owner") return `/proposals/${work.proposal_id}`;
  if (work.audience === "department_coordinator") {
    return `/review-queue/${work.proposal_id}`;
  }
  return null;
}

/**
 * A ResearchWork and the workflow it follows: the current stage, what the viewer may
 * do next, and the complete, append-only history.
 */
export function ResearchWorkPage({ me }: { me: Me }) {
  const { researchWorkId = "" } = useParams();
  const work = useResearchWork(researchWorkId);
  const workflow = useWorkflow(researchWorkId, work.isSuccess);
  const trackerId = useId();
  const historyId = useId();

  if (work.isPending) {
    return (
      <div className="page">
        <Skeleton label="Loading research work…" rows={4} variant="text" />
      </div>
    );
  }
  if (!work.data) return <Unavailable error={work.error} />;
  const data = work.data;
  const proposal = proposalLink(data);

  return (
    <div className="page">
      <PageHeader
        breadcrumb={[
          { label: "Dashboard", to: "/workspace" },
          { label: data.title },
        ]}
        title={data.title}
        meta={
          <>
            <StatusBadge status={data.status} />
            <span className="meta-item">
              {RESEARCH_TYPE_LABELS[data.research_type]} ·{" "}
              {data.department.name}
            </span>
            <span className="meta-item">
              <Icon name="eye" size={14} />
              <span>{visibilityOf(data)}</span>
            </span>
          </>
        }
        actions={
          proposal ? (
            <Button asChild variant="secondary">
              <Link to={proposal}>View proposal</Link>
            </Button>
          ) : null
        }
      />

      {workflow.isPending ? (
        <Skeleton label="Loading the workflow…" rows={3} />
      ) : workflow.isError ? (
        <ProblemNotice
          variant="page"
          error={workflow.error}
          title="The workflow couldn't be loaded"
          fallback="Nothing was changed. Try again in a moment."
          onRetry={() => void workflow.refetch()}
        />
      ) : (
        <>
          <section className="panel" aria-labelledby={trackerId}>
            <div className="panel__head">
              <h2 id={trackerId} className="panel__title">
                Workflow
              </h2>
              <span className="panel__note">
                {workflow.data.template.name}, version{" "}
                {workflow.data.template.version}
              </span>
            </div>
            <div className="panel__body">
              <StageTracker
                label="Workflow stages"
                stages={trackerStages(workflow.data)}
              />
            </div>
          </section>
          <div className="split">
            <div className="split__main">
              <DeliverablesSection
                me={me}
                workId={data.id}
                participant={
                  data.audience === "owner" || data.audience === "co_researcher"
                }
              />
              <MetadataSection me={me} workId={data.id} />
              <ClassificationSection me={me} workId={data.id} />
              <OutputsSection
                me={me}
                workId={data.id}
                canRequestPublication={
                  (data.status === "completed" || data.status === "archived") &&
                  (data.audience === "owner" ||
                    data.audience === "co_researcher")
                }
              />
              <TeamPanel me={me} workId={data.id} />
              <section className="section" aria-labelledby={historyId}>
                <h2 id={historyId} className="section__title">
                  History
                </h2>
                <p className="muted work-history__note">
                  Every step is recorded and never changes. Newest first.
                </p>
                <Timeline
                  label="Workflow history"
                  entries={historyEntries(workflow.data)}
                />
              </section>
            </div>
            <div className="split__aside">
              <NextStepPanel me={me} work={data} workflow={workflow.data} />
              <About work={data} workflow={workflow.data} />
            </div>
          </div>
        </>
      )}
    </div>
  );
}
