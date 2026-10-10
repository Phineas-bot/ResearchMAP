import { Badge } from "../../ui/Badge";
import { cx } from "../../ui/cx";
import { When } from "../../ui/When";
import {
  PDF_MEDIA_TYPE,
  type SubmissionVersion,
  versionFileUrl,
  versionViewUrl,
} from "./api";
import { ProcessingState } from "./ProcessingState";
import type { Me } from "../identity/api";
import { CompliancePanel } from "../compliance/CompliancePanel";
import { AssistancePanel } from "../ai_assistance/AssistancePanel";
import { fileSize, versionState } from "./versionState";

/** The nearest older clean version, which a summary of changes compares with. */
function earlierClean(
  versions: readonly SubmissionVersion[],
  version: SubmissionVersion,
): { id: string; versionNumber: number } | null {
  const earlier = versions
    .filter(
      (item) =>
        item.scan_status === "CLEAN" &&
        item.version_number < version.version_number,
    )
    .sort((left, right) => right.version_number - left.version_number)[0];
  return earlier
    ? { id: earlier.id, versionNumber: earlier.version_number }
    : null;
}

/** Design rule 3: identifiers in monospace. The full value stays on hover. */
function Checksum({ value }: { value: string }) {
  return (
    <span className="version-list__checksum">
      SHA-256{" "}
      <span className="mono" title={value} aria-hidden="true">
        {value.slice(0, 8)}…{value.slice(-8)}
      </span>
      <span className="visually-hidden">
        starting {value.slice(0, 8)}, ending {value.slice(-8)}
      </span>
    </span>
  );
}

/**
 * A submission's immutable versions, newest first, in the style of the revision trail.
 * Only clean versions have a download link; a clean PDF also opens in the browser
 * (RM-103). The server authorizes every view and download again.
 */
export function VersionList({
  label,
  versions,
  me,
  participant,
}: {
  /** The requirement, such as "Draft report". */
  label: string;
  versions: readonly SubmissionVersion[];
  me: Me;
  participant: boolean;
}) {
  return (
    <ol
      className="trail__list version-list"
      aria-label={`Versions of the ${label.toLowerCase()}`}
    >
      {versions.map((version) => {
        const state = versionState(version);
        return (
          <li className="trail__item" key={version.id}>
            <span
              className={cx(
                "rev-chip",
                version.submitted && "rev-chip--current",
              )}
              aria-hidden="true"
            >
              v{version.version_number}
            </span>
            <div className="trail__text">
              <span className="trail__line version-list__line">
                <span className="visually-hidden">
                  Version {version.version_number}.{" "}
                </span>
                <strong className="version-list__name">
                  {version.original_filename}
                </strong>
                <Badge tone={state.tone}>{state.label}</Badge>
                {version.submitted ? (
                  <Badge tone="neutral">Submitted</Badge>
                ) : null}
              </span>
              <span className="trail__meta">
                {fileSize(version.size_bytes)} · Uploaded by{" "}
                {version.uploaded_by.display_name},{" "}
                <When value={version.uploaded_at} /> ·{" "}
                <Checksum value={version.sha256} />
                {version.can_download &&
                version.media_type === PDF_MEDIA_TYPE ? (
                  <>
                    {" · "}
                    <a
                      className="link-quiet"
                      href={versionViewUrl(version.id)}
                      target="_blank"
                      rel="noopener noreferrer"
                      aria-label={`View version ${version.version_number} (opens in a new tab)`}
                    >
                      View
                    </a>
                  </>
                ) : null}
                {version.can_download ? (
                  <>
                    {" · "}
                    <a
                      className="link-quiet"
                      href={versionFileUrl(version.id)}
                      download
                      aria-label={`Download version ${version.version_number}`}
                    >
                      Download
                    </a>
                  </>
                ) : null}
              </span>
              {state.note ? (
                <span className="trail__meta">{state.note}</span>
              ) : null}
              {version.scan_status === "CLEAN" ? (
                <ProcessingState versionId={version.id} />
              ) : null}
              {version.scan_status === "CLEAN" ? (
                <CompliancePanel
                  me={me}
                  versionId={version.id}
                  versionNumber={version.version_number}
                  submitted={version.submitted}
                  participant={participant}
                />
              ) : null}
              {version.scan_status === "CLEAN" ? (
                <AssistancePanel
                  me={me}
                  versionId={version.id}
                  versionNumber={version.version_number}
                  earlier={earlierClean(versions, version)}
                />
              ) : null}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
