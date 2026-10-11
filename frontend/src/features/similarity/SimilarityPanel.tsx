import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AdvisoryPanel } from "../../ui/AdvisoryPanel";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { Disclosure } from "../../ui/Disclosure";
import { Notice, ProblemNotice } from "../../ui/States";
import { SimilarityBar } from "../../ui/SimilarityBar";
import { ExactTime, Rev } from "../../ui/When";
import type { Me } from "../identity/api";
import type { SimilarityEvidencePanel } from "../submission_reviews/api";
import {
  getSimilarityReports,
  PARAPHRASE_ALGORITHM,
  requestSimilarityRerun,
  similarityKeys,
  type SimilarityCoordinates,
  type SimilarityReport,
} from "./api";
import { ParaphraseReport } from "./ParaphraseReport";

function location(coordinates: SimilarityCoordinates) {
  const span = `${coordinates.start_offset}–${coordinates.end_offset}`;
  return coordinates.page_number === null
    ? `Characters ${span}`
    : `Page ${coordinates.page_number}, offsets ${span}`;
}

function EvidenceMatches({ report }: { report: SimilarityReport }) {
  if (report.matches.length === 0) {
    return (
      <p className="muted">
        No visible chunk matches were reported. Hidden sources do not affect
        this view or its counts.
      </p>
    );
  }
  return (
    <ol className="similarity-matches" aria-label="Visible similarity matches">
      {report.matches.map((match) => (
        <li key={`${match.target_chunk_id}:${match.source_chunk_id}`}>
          <div className="similarity-match__head">
            <strong>Match {match.ordinal}</strong>
            <SimilarityBar value={match.score} />
          </div>
          <div className="similarity-match__spans">
            <section aria-label={`Target span for match ${match.ordinal}`}>
              <div className="similarity-match__label">
                Target · {location(match.target_coordinates)}
              </div>
              <blockquote>{match.target_excerpt}</blockquote>
              <a href={match.target_file_url}>Open target file</a>
            </section>
            <section aria-label={`Source span for match ${match.ordinal}`}>
              <div className="similarity-match__label">
                Source · {location(match.source_coordinates)}
              </div>
              <blockquote>{match.source_excerpt}</blockquote>
              <a href={match.source_file_url}>Open source file</a>
            </section>
          </div>
        </li>
      ))}
    </ol>
  );
}

function EarlierRuns({ reports }: { reports: SimilarityReport[] }) {
  if (reports.length < 2) return null;
  return (
    <Disclosure summary={`Earlier runs (${reports.length - 1})`}>
      <ol className="similarity-history">
        {reports.slice(1).map((item) => (
          <li key={item.id}>
            <Badge tone={item.status === "COMPLETE" ? "success" : "neutral"}>
              {item.status.toLowerCase()}
            </Badge>{" "}
            {item.algorithm_version === PARAPHRASE_ALGORITHM ? null : (
              <>
                <Badge tone="neutral">Earlier method</Badge>{" "}
              </>
            )}
            <ExactTime value={item.completed_at ?? item.queued_at} /> ·{" "}
            {item.algorithm_version === PARAPHRASE_ALGORITHM
              ? `${(item.sources ?? []).length} source projects`
              : `${item.matches.length} chunk matches`}
          </li>
        ))}
      </ol>
    </Disclosure>
  );
}

export function SimilarityPanel({
  me,
  versionId,
  versionNumber,
  initial,
}: {
  me: Me;
  versionId: string;
  versionNumber: number;
  initial: SimilarityEvidencePanel;
}) {
  const queryClient = useQueryClient();
  const reports = useQuery({
    queryKey: similarityKeys.reports(versionId),
    queryFn: ({ signal }) => getSimilarityReports(versionId, signal),
  });
  const latest = reports.data?.items[0];
  const rerun = useMutation({
    mutationFn: () =>
      requestSimilarityRerun(me.csrf_token, versionId, crypto.randomUUID()),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: similarityKeys.reports(versionId),
      });
    },
  });
  const status = latest?.status ?? initial.run_status;
  const evidenceStatus =
    latest?.status === "COMPLETE"
      ? "AVAILABLE"
      : latest?.status === "FAILED"
        ? "UNAVAILABLE"
        : latest
          ? "PENDING"
          : initial.status;
  return (
    <AdvisoryPanel
      title="Similarity"
      headingLevel={2}
      provenance={
        <>
          On <Rev n={versionNumber} /> · {status ?? "No run"}
        </>
      }
      disclaimer="Informs review. It is not a finding of plagiarism or misconduct. Sources you can't see don't appear here and aren't counted."
      action={
        latest?.can_rerun ? (
          <Button
            variant="advisory"
            size="sm"
            disabled={rerun.isPending}
            onClick={() => rerun.mutate()}
          >
            {rerun.isPending ? "Queuing…" : "Run again"}
          </Button>
        ) : undefined
      }
    >
      {evidenceStatus === "PENDING" ? (
        <p>
          <Badge tone="warning">Pending</Badge> The exact-version comparison is
          still running.
        </p>
      ) : evidenceStatus === "UNAVAILABLE" ? (
        <p>
          <Badge tone="neutral">Unavailable</Badge>{" "}
          {latest?.failure?.message ??
            "No completed similarity report is available."}
        </p>
      ) : latest?.algorithm_version === PARAPHRASE_ALGORITHM ? (
        <>
          <ParaphraseReport report={latest} />
          <EarlierRuns reports={reports.data?.items ?? []} />
        </>
      ) : latest ? (
        <>
          <p>
            <Badge tone="info">Available</Badge> Ranked chunk matches preserve
            both source spans.
          </p>
          <Disclosure
            summary="About this analysis"
            className="similarity-provenance"
          >
            <dl className="facts">
              <dt>Completed</dt>
              <dd>
                <ExactTime value={latest.completed_at ?? latest.queued_at} />
              </dd>
              <dt>Corpus</dt>
              <dd>{latest.corpus.definition}</dd>
              <dt>Corpus version</dt>
              <dd className="mono">{latest.corpus.id}</dd>
              <dt>Algorithm</dt>
              <dd>{latest.algorithm_version}</dd>
              <dt>Runtime</dt>
              <dd>
                {latest.runtime_ms === null
                  ? "Unavailable"
                  : `${latest.runtime_ms} ms`}
              </dd>
              <dt>Excluded</dt>
              <dd>
                Target version, same-document versions and approved template
                chunks
              </dd>
            </dl>
          </Disclosure>
          <EvidenceMatches report={latest} />
          <EarlierRuns reports={reports.data?.items ?? []} />
        </>
      ) : (
        <p>
          <Badge tone="info">Available</Badge> {initial.matches.length} visible
          matches are attached to this exact version.
        </p>
      )}
      {reports.isError ? (
        <ProblemNotice
          title="Latest run details couldn't be refreshed"
          error={reports.error}
          fallback="The review snapshot remains available."
          onRetry={() => void reports.refetch()}
        />
      ) : null}
      {rerun.isSuccess ? (
        <Notice tone="success" title="Similarity run queued">
          The prior report remains unchanged in the run history.
        </Notice>
      ) : null}
      {rerun.isError ? (
        <ProblemNotice
          title="The similarity run couldn't be queued"
          error={rerun.error}
          fallback="Try again after the current run finishes."
        />
      ) : null}
    </AdvisoryPanel>
  );
}
