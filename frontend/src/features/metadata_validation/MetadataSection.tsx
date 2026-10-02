import { useId, useState } from "react";

import { AdvisoryPanel } from "../../ui/AdvisoryPanel";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { ProblemNotice, Skeleton } from "../../ui/States";
import { When } from "../../ui/When";
import { useMetadataSuggestion } from "../ai_assistance/queries";
import type { Me } from "../identity/api";
import type {
  MetadataCandidate,
  MetadataField,
  SubmissionMetadata,
  ValidatedValue,
} from "./api";
import { FIELD_LABELS, sourceText, STATUS } from "./labels";
import { MetadataDecisionForm } from "./MetadataDecisionForm";
import { useWorkMetadata } from "./queries";

const DISCLAIMER =
  "A suggestion. It becomes submission metadata only when someone who may validate accepts or corrects it.";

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

/** Extracted text is shown only as text: React escapes it, so markup never renders. */
function ExtractedText({ candidate }: { candidate: MetadataCandidate }) {
  if (candidate.outcome === "NOT_FOUND") {
    return <p className="muted">Nothing was found in this version.</p>;
  }
  if (candidate.field === "KEYWORDS") {
    return (
      <>
        <ul className="chips" aria-label="Suggested keywords">
          {(candidate.normalized_keywords ?? []).map((keyword) => (
            <li className="chip" key={keyword}>
              {keyword}
            </li>
          ))}
        </ul>
        <p className="metadata-candidate__original muted">
          As written: {candidate.extracted_value}
        </p>
      </>
    );
  }
  return (
    <p className="metadata-candidate__value">{candidate.extracted_value}</p>
  );
}

function PendingCandidate({
  me,
  workId,
  candidate,
}: {
  me: Me;
  workId: string;
  candidate: MetadataCandidate;
}) {
  const [deciding, setDeciding] = useState(false);
  const assisted = useMetadataSuggestion(
    candidate.source.submission_version_id,
    candidate.field,
  );
  const suggestion = assisted
    ? {
        reportId: assisted.reportId,
        value: assisted.claim.keywords
          ? assisted.claim.keywords.join(", ")
          : (assisted.claim.text ?? ""),
      }
    : null;
  return (
    <AdvisoryPanel
      title={`Suggested ${FIELD_LABELS[candidate.field].toLowerCase()}`}
      headingLevel={3}
      provenance={
        <>
          From <Version n={candidate.source.version_number} /> ·{" "}
          {sourceText(candidate)}
        </>
      }
      disclaimer={DISCLAIMER}
      action={
        candidate.can_decide && !deciding ? (
          <Button variant="advisory" onClick={() => setDeciding(true)}>
            Validate
          </Button>
        ) : null
      }
    >
      <ExtractedText candidate={candidate} />
      {candidate.submitted ? null : (
        <p className="muted">
          This version isn't submitted yet, so its suggestions can't be
          validated.
        </p>
      )}
      {deciding ? (
        <MetadataDecisionForm
          me={me}
          workId={workId}
          candidate={candidate}
          suggestion={suggestion}
          onDone={() => setDeciding(false)}
        />
      ) : null}
    </AdvisoryPanel>
  );
}

function ValidatedFact({
  field,
  value,
}: {
  field: MetadataField;
  value: ValidatedValue | null;
}) {
  const label =
    field === "TITLE"
      ? "Validated document title"
      : `Validated ${FIELD_LABELS[field].toLowerCase()}`;
  return (
    <>
      <dt>{label}</dt>
      <dd>
        {value === null ? (
          <span className="muted">Not validated yet</span>
        ) : (
          <>
            <span className="metadata-fact__value">
              {value.keywords ? value.keywords.join(", ") : value.value}
            </span>
            <span className="metadata-fact__meta muted">
              Validated by {value.validated_by.display_name},{" "}
              <When value={value.validated_at} /> · revision {value.revision}
            </span>
          </>
        )}
      </dd>
    </>
  );
}

function EarlierCandidate({ candidate }: { candidate: MetadataCandidate }) {
  const status = STATUS[candidate.status];
  const decision = candidate.decision;
  return (
    <li className="metadata-earlier__item">
      <span className="metadata-earlier__line">
        <strong>{FIELD_LABELS[candidate.field]}</strong> from{" "}
        <Version n={candidate.source.version_number} />
        <Badge tone={status.tone}>{status.label}</Badge>
      </span>
      <span className="metadata-earlier__text">
        {candidate.outcome === "NOT_FOUND"
          ? "Nothing was found."
          : candidate.field === "KEYWORDS"
            ? (candidate.normalized_keywords ?? []).join(", ")
            : candidate.extracted_value}
      </span>
      {decision ? (
        <span className="muted metadata-earlier__meta">
          {decision.decided_by.display_name},{" "}
          <When value={decision.decided_at} />
          {decision.corrected_value || decision.corrected_keywords
            ? ` · corrected to “${decision.corrected_value ?? (decision.corrected_keywords ?? []).join(", ")}”`
            : null}
          {decision.rationale ? ` · “${decision.rationale}”` : null}
        </span>
      ) : candidate.superseded_at ? (
        <span className="muted metadata-earlier__meta">
          Replaced by a newer suggestion,{" "}
          <When value={candidate.superseded_at} />
        </span>
      ) : null}
    </li>
  );
}

function SubmissionBlock({
  me,
  workId,
  item,
}: {
  me: Me;
  workId: string;
  item: SubmissionMetadata;
}) {
  const titleId = useId();
  const pending = item.candidates.filter(
    (candidate) => candidate.status === "PENDING",
  );
  const earlier = item.candidates.filter(
    (candidate) => candidate.status !== "PENDING",
  );
  return (
    <section className="panel metadata-submission" aria-labelledby={titleId}>
      <h3 id={titleId} className="metadata-submission__title">
        {item.requirement.label}
      </h3>
      <dl className="facts">
        <ValidatedFact field="TITLE" value={item.validated_document_title} />
        <ValidatedFact field="ABSTRACT" value={item.validated_abstract} />
        <ValidatedFact field="KEYWORDS" value={item.validated_keywords} />
      </dl>
      {pending.map((candidate) => (
        <PendingCandidate
          key={candidate.id}
          me={me}
          workId={workId}
          candidate={candidate}
        />
      ))}
      {earlier.length > 0 ? (
        <div className="metadata-earlier">
          <h4 className="metadata-earlier__title">
            Decided and replaced suggestions
          </h4>
          <ul className="metadata-earlier__list">
            {earlier.map((candidate) => (
              <EarlierCandidate key={candidate.id} candidate={candidate} />
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

/**
 * Metadata suggested from each processed version, and the metadata people have
 * validated. Suggestions are advisory; only an accepted or corrected one becomes the
 * submission's metadata, and none of it renames the research work.
 */
export function MetadataSection({ me, workId }: { me: Me; workId: string }) {
  const titleId = useId();
  const metadata = useWorkMetadata(workId);
  const shown =
    metadata.data?.submissions.filter(
      (item) => item.candidates.length > 0 || item.history.length > 0,
    ) ?? [];

  return (
    <section className="section" aria-labelledby={titleId}>
      <h2 id={titleId} className="section__title">
        Document metadata
      </h2>
      {metadata.isPending ? (
        <Skeleton label="Loading document metadata…" rows={2} />
      ) : metadata.isError ? (
        <ProblemNotice
          error={metadata.error}
          title="The document metadata couldn't be loaded"
          fallback="Nothing was changed. Try again in a moment."
          onRetry={() => void metadata.refetch()}
        />
      ) : (
        <>
          <dl className="facts metadata-registered">
            <dt>Registered title</dt>
            <dd>{metadata.data.registered_title}</dd>
          </dl>
          {shown.length === 0 ? (
            <p className="muted">
              Nothing has been suggested yet. Suggestions appear once a file has
              been processed.
            </p>
          ) : (
            shown.map((item) => (
              <SubmissionBlock
                key={item.submission_id}
                me={me}
                workId={workId}
                item={item}
              />
            ))
          )}
          <p className="muted metadata-note">
            {metadata.data.can_validate
              ? "You can validate suggestions from submitted versions. Validating never changes the registered title."
              : "You can read these suggestions. Validating them is for the researchers and the work's governance staff."}
          </p>
        </>
      )}
    </section>
  );
}
