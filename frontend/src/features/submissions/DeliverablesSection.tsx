import { useId } from "react";

import { Badge } from "../../ui/Badge";
import { cx } from "../../ui/cx";
import { Icon, type IconName } from "../../ui/Icon";
import { Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { When } from "../../ui/When";
import type { Submission } from "./api";
import { useSubmissions } from "./queries";

const ICONS: Record<Submission["state"], IconName> = {
  UPCOMING: "doc",
  MISSING: "alert",
  READY: "check",
  SUBMITTED: "check",
  CORRECTIONS_REQUESTED: "alert",
};

/** What the state means for the researcher. Nothing may suggest a file exists yet. */
function StateText({ item }: { item: Submission }) {
  switch (item.state) {
    case "UPCOMING":
      return <>Upcoming, due at {item.stage.name}</>;
    case "MISSING":
      return <>Missing, due at this stage</>;
    case "READY":
      return <>Ready to submit</>;
    case "SUBMITTED":
      return (
        <>
          Submitted
          {item.file_attached ? null : " — no file attached"}
          {item.submitted_at ? (
            <>
              {" · "}
              <When value={item.submitted_at} />
            </>
          ) : null}
        </>
      );
    case "CORRECTIONS_REQUESTED":
      return <>Corrections requested at {item.corrections_from ?? "review"}</>;
  }
}

/**
 * The submissions the work's workflow requires, each with its state, and the next one
 * to deliver. The server derives the states; the page only shows them.
 */
export function DeliverablesSection({ workId }: { workId: string }) {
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
              <li
                key={item.id}
                className={cx(
                  "deliverables__item",
                  (item.state === "MISSING" ||
                    item.state === "CORRECTIONS_REQUESTED") &&
                    "checklist__missing",
                )}
              >
                <Icon name={ICONS[item.state]} size={18} />
                <span className="deliverables__label">
                  {item.requirement.label}
                  {item.is_next ? (
                    <Badge tone="attention">Next deliverable</Badge>
                  ) : null}
                </span>
                <span className="checklist__state">
                  <StateText item={item} />
                </span>
              </li>
            ))}
          </ul>
          <p className="muted deliverables__note">
            Files are attached to submissions in a later release. Until then a
            submission records the workflow step only.
          </p>
        </div>
      )}
    </section>
  );
}
