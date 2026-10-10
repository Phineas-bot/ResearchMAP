import { useId, useState } from "react";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { cx } from "../../ui/cx";
import { Icon, type IconName } from "../../ui/Icon";
import { Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { When } from "../../ui/When";
import type { Me } from "../identity/api";
import type { Submission, SubmissionList } from "./api";
import { useSubmissions } from "./queries";
import { UploadForm } from "./UploadForm";
import { VersionList } from "./VersionList";

const ICONS: Record<Submission["state"], IconName> = {
  UPCOMING: "doc",
  MISSING: "alert",
  READY: "check",
  SUBMITTED: "check",
  CORRECTIONS_REQUESTED: "alert",
};

function versionNumber(item: Submission, id: string | null): number | null {
  return (
    item.versions.find((version) => version.id === id)?.version_number ?? null
  );
}

/** What the state means for the researcher, naming the exact version where there is one. */
function StateText({ item }: { item: Submission }) {
  switch (item.state) {
    case "UPCOMING":
      return <>Upcoming, due at {item.stage.name}</>;
    case "MISSING":
      return <>Missing, due at this stage</>;
    case "READY": {
      const number = versionNumber(item, item.submittable_version_id);
      return (
        <>
          Ready to submit
          {number === null ? null : (
            <> — version {number} passed its malware scan</>
          )}
        </>
      );
    }
    case "SUBMITTED": {
      const number = versionNumber(item, item.submitted_version_id);
      return (
        <>
          Submitted
          {item.submitted_version_id === null
            ? " — no file attached"
            : number === null
              ? null
              : ` — version ${number}`}
          {item.submitted_at ? (
            <>
              {" · "}
              <When value={item.submitted_at} />
            </>
          ) : null}
        </>
      );
    }
    case "CORRECTIONS_REQUESTED":
      return <>Corrections requested at {item.corrections_from ?? "review"}</>;
  }
}

function Requirement({
  me,
  workId,
  item,
  policy,
  participant,
}: {
  me: Me;
  workId: string;
  item: Submission;
  policy: SubmissionList["upload_policy"];
  participant: boolean;
}) {
  const [uploading, setUploading] = useState(false);
  return (
    <li
      className={cx(
        "deliverables__item",
        (item.state === "MISSING" || item.state === "CORRECTIONS_REQUESTED") &&
          "checklist__missing",
      )}
    >
      <Icon name={ICONS[item.state]} size={18} />
      <span className="deliverables__label">
        {item.requirement.label}
        {item.is_next ? <Badge tone="attention">Next deliverable</Badge> : null}
      </span>
      <span className="checklist__state">
        <StateText item={item} />
      </span>
      {item.can_upload && !uploading ? (
        <span className="deliverables__action">
          <Button variant="secondary" onClick={() => setUploading(true)}>
            Upload file
          </Button>
        </span>
      ) : null}
      {uploading || item.versions.length > 0 ? (
        <div className="deliverables__detail">
          {uploading ? (
            <div className="panel panel__body">
              <UploadForm
                me={me}
                workId={workId}
                submission={item}
                policy={policy}
                onDone={() => setUploading(false)}
              />
            </div>
          ) : null}
          {item.versions.length > 0 ? (
            <VersionList
              label={item.requirement.label}
              versions={item.versions}
              me={me}
              participant={participant}
            />
          ) : null}
        </div>
      ) : null}
    </li>
  );
}

/**
 * The submissions the work's workflow requires, each with its state, its versions and
 * the next one to deliver. The server derives the states and decides who sees which
 * versions; the page only shows them.
 */
export function DeliverablesSection({
  me,
  workId,
  participant,
}: {
  me: Me;
  workId: string;
  /** The viewer takes part in the work as a researcher, so sees unsubmitted versions. */
  participant: boolean;
}) {
  const titleId = useId();
  const submissions = useSubmissions(workId);

  return (
    <section className="section" aria-labelledby={titleId}>
      <h2 id={titleId} className="section__title">
        Deliverables
      </h2>
      {submissions.isPending ? (
        <Skeleton label="Loading deliverables…" rows={2} />
      ) : submissions.isError ? (
        <ProblemNotice
          error={submissions.error}
          title="The deliverables couldn't be loaded"
          fallback="Nothing was changed. Try again in a moment."
          onRetry={() => void submissions.refetch()}
        />
      ) : !submissions.data.prepared ? (
        <Notice tone="info" title="Requirements are being prepared.">
          The submissions this workflow requires appear here in a moment.
        </Notice>
      ) : submissions.data.items.length === 0 ? (
        <p className="muted">This workflow requires no submissions.</p>
      ) : (
        <div className="panel deliverables">
          <ul className="checklist" aria-label="Required submissions">
            {submissions.data.items.map((item) => (
              <Requirement
                key={item.id}
                me={me}
                workId={workId}
                item={item}
                policy={submissions.data.upload_policy}
                participant={participant}
              />
            ))}
          </ul>
          <p className="muted deliverables__note">
            {participant
              ? "Files are kept exactly as uploaded and scanned for malware first. Until a version is submitted, only the researchers taking part in this work can see it; a submitted version is also visible to the work's supervisor, its examiner and its governance staff."
              : "Files are kept exactly as uploaded. You see a version once it has been submitted."}
          </p>
        </div>
      )}
    </section>
  );
}
