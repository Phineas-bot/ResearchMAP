import { Link, useParams } from "react-router-dom";

import { AdvisoryPanel } from "../../ui/AdvisoryPanel";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { PageHeader } from "../../ui/PageHeader";
import { Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { ExactTime, Rev } from "../../ui/When";
import type { Me } from "../identity/api";
import { SimilarityPanel } from "../similarity/SimilarityPanel";
import { AskThesis } from "../thesis_questions/AskThesis";
import type { ReviewDetail } from "./api";
import { useReview } from "./queries";
import { ReviewDecisionForm } from "./ReviewDecisionForm";

const QUEUE = { label: "Research review queue", to: "/research-reviews" };

function ComplianceEvidence({ review }: { review: ReviewDetail }) {
  const panel = review.evidence.compliance;
  return (
    <AdvisoryPanel
      title="Compliance"
      headingLevel={2}
      provenance={
        <>
          On <Rev n={review.source_version.version_number} /> ·{" "}
          {panel.run_status ?? "No run"}
        </>
      }
      disclaimer="Checks the exact file against a faculty standard. It gives no grade and makes no academic decision."
    >
      {panel.status === "PENDING" ? (
        <p>
          <Badge tone="warning">Pending</Badge> The deterministic check is still
          running.
        </p>
      ) : panel.status === "UNAVAILABLE" ? (
        <p>
          <Badge tone="neutral">Unavailable</Badge>{" "}
          {panel.reason === "NO_APPLICABLE_STANDARD"
            ? "No standard applied at submission time."
            : "No completed compliance report is available."}
        </p>
      ) : (
        <>
          <p>
            <Badge tone="info">Available</Badge> Outcomes are shown separately
            for every rule.
          </p>
          <ol className="review-findings" aria-label="Compliance findings">
            {(panel.findings ?? []).map((finding) => (
              <li key={finding.ordinal}>
                <strong>{finding.title}</strong>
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
                {finding.advisory_evidence ? (
                  <span className="muted">Unverified derived evidence</span>
                ) : null}
              </li>
            ))}
          </ol>
        </>
      )}
    </AdvisoryPanel>
  );
}

function UnavailableEvidence({
  title,
  version,
}: {
  title: string;
  version: number;
}) {
  return (
    <AdvisoryPanel
      title={title}
      headingLevel={2}
      provenance={
        <>
          On <Rev n={version} />
        </>
      }
      disclaimer="Unavailable evidence is never treated as a zero, a pass or a combined score."
    >
      <p>
        <Badge tone="neutral">Unavailable</Badge> This evidence source is not
        implemented in V1.
      </p>
    </AdvisoryPanel>
  );
}

function DecisionHistory({ review }: { review: ReviewDetail }) {
  if (review.decisions.length === 0) return null;
  return (
    <section className="panel" aria-labelledby="review-decisions-title">
      <div className="panel__head">
        <h2 id="review-decisions-title" className="panel__title">
          Decision history
        </h2>
      </div>
      <ol className="panel__body review-decision-history">
        {review.decisions.map((decision) => (
          <li key={decision.id}>
            <span className="review-decision-history__head">
              <Badge
                tone={decision.outcome === "ESCALATE" ? "attention" : "success"}
              >
                {decision.outcome.replaceAll("_", " ")}
              </Badge>
              <ExactTime value={decision.decided_at} />
            </span>
            <blockquote>{decision.rationale}</blockquote>
          </li>
        ))}
      </ol>
    </section>
  );
}

export function ResearchReviewPage({ me }: { me: Me }) {
  const { reviewId = "" } = useParams();
  const review = useReview(reviewId);
  if (review.isPending) {
    return (
      <div className="page">
        <PageHeader breadcrumb={[QUEUE]} title="Loading review…" />
        <Skeleton label="Loading the review evidence…" rows={4} />
      </div>
    );
  }
  if (!review.data) {
    return (
      <div className="page">
        <PageHeader breadcrumb={[QUEUE]} title="Review unavailable" />
        <ProblemNotice
          variant="page"
          title="This review couldn't be opened"
          error={review.error}
          fallback="Your assignment may have changed, or the review is no longer visible."
          onRetry={() => void review.refetch()}
        />
      </div>
    );
  }
  const item = review.data;
  return (
    <div className="page">
      <PageHeader
        breadcrumb={[QUEUE, { label: item.research_work.title }]}
        title={item.research_work.title}
        description="Review the exact file and each evidence source separately before deciding."
        meta={
          <>
            <Badge tone={item.status === "ESCALATED" ? "attention" : "info"}>
              {item.status.toLowerCase()}
            </Badge>
            <span>{item.workflow.stage.replaceAll("_", " ")}</span>
          </>
        }
      />
      <section className="panel" aria-labelledby="review-file-title">
        <div className="panel__head">
          <h2 id="review-file-title" className="panel__title">
            Exact submitted file
          </h2>
          {/* A PDF opens in the browser (RM-103); any version can be downloaded. */}
          <Button asChild size="sm" variant="secondary">
            {item.source_version.view_url ? (
              <a
                href={item.source_version.view_url}
                target="_blank"
                rel="noopener noreferrer"
                aria-label="View the submitted file (opens in a new tab)"
              >
                View
              </a>
            ) : (
              <a href={item.source_version.file_url} download>
                Download
              </a>
            )}
          </Button>
        </div>
        <dl className="panel__body facts review-source-facts">
          <dt>File</dt>
          <dd>
            {item.source_version.filename}
            {item.source_version.view_url ? (
              <>
                {" · "}
                <a
                  className="link-quiet"
                  href={item.source_version.file_url}
                  download
                >
                  Download
                </a>
              </>
            ) : null}
          </dd>
          <dt>Version</dt>
          <dd>
            <Rev n={item.source_version.version_number} />
          </dd>
          <dt>Checksum</dt>
          <dd className="mono review-checksum">{item.source_version.sha256}</dd>
          <dt>Submitted</dt>
          <dd>
            <ExactTime value={item.source_version.submitted_at} />
          </dd>
        </dl>
      </section>

      <AskThesis
        me={me}
        caseId={item.id}
        versionNumber={item.source_version.version_number}
      />

      <div className="review-evidence-grid">
        <ComplianceEvidence review={item} />
        <div className="review-similarity">
          <SimilarityPanel
            me={me}
            versionId={item.source_version.id}
            versionNumber={item.source_version.version_number}
            initial={item.evidence.similarity}
          />
        </div>
        <UnavailableEvidence
          title="AI-risk signals"
          version={item.source_version.version_number}
        />
      </div>

      {item.status === "ESCALATED" ? (
        <Notice tone="warning" title="Escalated to faculty governance">
          The workflow remains at this review stage until a Faculty
          Administrator or Dean resolves it.
        </Notice>
      ) : null}
      <DecisionHistory review={item} />
      {item.can_decide && item.allowed_outcomes.length > 0 ? (
        <section className="panel" aria-labelledby="review-decision-title">
          <div className="panel__head">
            <h2 id="review-decision-title" className="panel__title">
              Decision
            </h2>
            <span className="panel__note">
              On <Rev n={item.source_version.version_number} />
            </span>
          </div>
          <ReviewDecisionForm
            me={me}
            reviewId={item.id}
            workflowRevision={item.workflow.revision}
            allowedOutcomes={item.allowed_outcomes}
          />
        </section>
      ) : item.status === "DECIDED" ? (
        <Notice tone="success" title="This review is decided.">
          Its source, evidence snapshot and decision are immutable.
        </Notice>
      ) : null}
      <p className="muted review-return-link">
        <Link to={QUEUE.to}>Return to review queue</Link>
      </p>
    </div>
  );
}
