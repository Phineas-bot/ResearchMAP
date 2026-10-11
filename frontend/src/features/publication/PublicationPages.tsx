import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { PageHeader } from "../../ui/PageHeader";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { isFiltered, NO_FILTER, useResearchFilter } from "../semesters/filters";
import {
  ResearchChips,
  ResearchFilterBar,
} from "../semesters/ResearchFilterBar";
import { EmptyState, Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { ExactTime, Rev } from "../../ui/When";
import type { Me } from "../identity/api";
import { OUTPUT_TYPE_LABELS } from "../submissions/api";
import type {
  MetadataField,
  PublicationRecord,
  PublicationRequest,
} from "./api";
import { PublicationDecisionForm } from "./PublicationDecisionForm";
import { PublicationRequestForm } from "./PublicationRequestForm";
import { PublicationWithdrawalForm } from "./PublicationWithdrawalForm";
import {
  usePublicationOptions,
  usePublicationOutput,
  usePublicationQueue,
  usePublicationRequest,
  usePublicationSources,
} from "./queries";

const QUEUE = { label: "Publication requests", to: "/publication-requests" };
const FIELD_LABELS: Record<MetadataField, string> = {
  TITLE: "Title",
  PUBLIC_SUMMARY: "Public summary",
  RESEARCH_TYPE: "Research type",
  OUTPUT_TYPE: "Output type",
  FACULTY: "Faculty",
  DEPARTMENT: "Department",
};

function stateBadge(state: PublicationRequest["state"]) {
  return (
    <Badge
      tone={
        state === "APPROVED"
          ? "success"
          : state === "REJECTED"
            ? "danger"
            : "attention"
      }
    >
      {state.toLowerCase()}
    </Badge>
  );
}

export function PublicationRequestPage({ me }: { me: Me }) {
  const { outputId = "" } = useParams();
  const output = usePublicationOutput(outputId);
  const sources = usePublicationSources(output.data?.research_work_id);
  const options = usePublicationOptions(outputId);
  const loading =
    output.isPending ||
    options.isPending ||
    (output.isSuccess && sources.isPending);
  const error = output.error ?? sources.error ?? options.error;

  return (
    <div className="page publication-page">
      <PageHeader
        breadcrumb={[
          { label: "Research", to: "/research" },
          { label: "Request publication" },
        ]}
        title="Request publication"
        description="Choose exactly what may enter the governed public projection."
      />
      {loading ? (
        <Skeleton
          label="Loading the publication request..."
          rows={4}
          variant="text"
        />
      ) : error ? (
        <ProblemNotice
          variant="page"
          title="The publication request couldn't be opened"
          error={error}
          fallback="The output may not exist, or it is not available to your active role."
          onRetry={() => {
            void output.refetch();
            void sources.refetch();
            void options.refetch();
          }}
        />
      ) : output.data && sources.data && options.data ? (
        <>
          <section className="panel" aria-labelledby="publication-output-title">
            <div className="panel__head">
              <h2 id="publication-output-title" className="panel__title">
                Output
              </h2>
              <span className="panel__note">
                {OUTPUT_TYPE_LABELS[output.data.output_type]}
              </span>
            </div>
            <div className="panel__body">
              <strong>{output.data.title}</strong>
              {output.data.description ? (
                <p>{output.data.description}</p>
              ) : null}
            </div>
          </section>
          <PublicationRequestForm
            me={me}
            output={output.data}
            sources={sources.data}
            options={options.data}
          />
        </>
      ) : null}
    </div>
  );
}

export function PublicationQueuePage() {
  const [filter, setFilter] = useState<"PENDING" | "DECIDED">("PENDING");
  const [research, setResearch] = useResearchFilter();
  const requests = usePublicationQueue(filter, research);
  const items = requests.data?.items ?? [];

  return (
    <div className="page publication-page">
      <PageHeader
        title="Publication requests"
        description="Faculty-scoped rights, eligibility, file intent and embargo evidence"
      />
      <SegmentedControl
        label="Publication request state"
        value={filter}
        options={[
          { value: "PENDING", label: "Pending" },
          { value: "DECIDED", label: "Decided" },
        ]}
        onValueChange={setFilter}
      />
      <ResearchFilterBar filter={research} onChange={setResearch} />
      {requests.isPending ? (
        <Skeleton label="Loading publication requests..." rows={3} />
      ) : null}
      {requests.isError ? (
        <ProblemNotice
          variant="page"
          title="The publication queue couldn't be loaded"
          error={requests.error}
          fallback="Try again in a moment."
          onRetry={() => void requests.refetch()}
        />
      ) : null}
      {requests.isSuccess && items.length === 0 && isFiltered(research) ? (
        <EmptyState
          icon="search"
          title="No publication requests match these filters"
          actions={
            <Button onClick={() => setResearch(NO_FILTER)}>
              Show every research type and semester
            </Button>
          }
        >
          <p>Choose another research type or semester.</p>
        </EmptyState>
      ) : null}
      {requests.isSuccess && items.length === 0 && !isFiltered(research) ? (
        <EmptyState
          icon="doc"
          title={
            filter === "PENDING"
              ? "No publication requests need review"
              : "No publication decisions recorded"
          }
        >
          <p>
            Requests appear here only when they belong to your active faculty
            role.
          </p>
        </EmptyState>
      ) : null}
      {items.length > 0 ? (
        <div className="rows rows--publication">
          <div className="rows__head" aria-hidden="true">
            <span>Output</span>
            <span>Requester</span>
            <span>Release</span>
            <span>Status</span>
            <span>Requested</span>
          </div>
          <ul className="rows__list" aria-label="Publication requests">
            {items.map((item) => (
              <li className="rows__row publication-row" key={item.id}>
                <div className="publication-row__output">
                  <strong>{item.output.title}</strong>
                  <span className="publication-row__meta">
                    <span>{item.research_work.department}</span>
                    <ResearchChips
                      researchType={item.research_work.research_type}
                    />
                  </span>
                </div>
                <div className="publication-row__requester">
                  <span>{item.requested_by.display_name}</span>
                  <span className="muted">{item.research_work.faculty}</span>
                </div>
                <span>
                  {item.file_intent.full_text_permission
                    ? "Metadata + full text"
                    : "Metadata only"}
                </span>
                {stateBadge(item.state)}
                <div className="publication-row__action">
                  <ExactTime value={item.requested_at} />
                  <Button asChild size="sm" variant="primary">
                    <Link to={"/publication-requests/" + item.id}>
                      Review request
                    </Link>
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

export function PublicationReviewPage({ me }: { me: Me }) {
  const { requestId = "" } = useParams();
  const request = usePublicationRequest(requestId);

  if (request.isPending) {
    return (
      <div className="page publication-page">
        <PageHeader
          breadcrumb={[QUEUE]}
          title="Loading publication request..."
        />
        <Skeleton
          label="Loading publication evidence..."
          rows={4}
          variant="text"
        />
      </div>
    );
  }
  if (!request.data) {
    return (
      <div className="page publication-page">
        <PageHeader
          breadcrumb={[QUEUE]}
          title="Publication request unavailable"
        />
        <ProblemNotice
          variant="page"
          title="This publication request couldn't be opened"
          error={request.error}
          fallback="It may not exist, or it is outside your active faculty role."
          onRetry={() => void request.refetch()}
        />
      </div>
    );
  }
  const item = request.data;
  const source = item.file_intent.source_submission_version;
  return (
    <div className="page publication-page">
      <PageHeader
        breadcrumb={[QUEUE, { label: item.output.title }]}
        title={item.output.title}
        description="Review the frozen request evidence before recording a terminal decision."
        meta={stateBadge(item.state)}
      />
      <div className="publication-evidence-grid">
        <section className="panel" aria-labelledby="publication-scope-title">
          <div className="panel__head">
            <h2 id="publication-scope-title" className="panel__title">
              Scope and eligibility
            </h2>
          </div>
          <dl className="panel__body facts">
            <dt>Research type</dt>
            <dd>{item.research_work.research_type.replaceAll("_", " ")}</dd>
            <dt>Faculty</dt>
            <dd>{item.research_work.faculty}</dd>
            <dt>Department</dt>
            <dd>{item.research_work.department}</dd>
            <dt>Work status</dt>
            <dd>{item.eligibility.work_status}</dd>
            <dt>Requested by</dt>
            <dd>{item.requested_by.display_name}</dd>
            <dt>Requested</dt>
            <dd>
              <ExactTime value={item.requested_at} />
            </dd>
          </dl>
        </section>
        <section className="panel" aria-labelledby="publication-content-title">
          <div className="panel__head">
            <h2 id="publication-content-title" className="panel__title">
              Requested public content
            </h2>
          </div>
          <div className="panel__body publication-content">
            <ul className="publication-field-list">
              {item.metadata_fields.map((field) => (
                <li key={field}>{FIELD_LABELS[field]}</li>
              ))}
            </ul>
            {item.public_summary ? (
              <blockquote>{item.public_summary}</blockquote>
            ) : null}
            <dl className="facts">
              <dt>Public authors</dt>
              <dd>
                {item.authors.length
                  ? item.authors.map((author) => author.display_name).join(", ")
                  : "None selected"}
              </dd>
              <dt>Research areas</dt>
              <dd>
                {item.research_areas.length
                  ? item.research_areas.map((area) => area.name).join(", ")
                  : "None selected"}
              </dd>
            </dl>
          </div>
        </section>
      </div>
      <section className="panel" aria-labelledby="publication-rights-title">
        <div className="panel__head">
          <h2 id="publication-rights-title" className="panel__title">
            Rights, file intent and embargo
          </h2>
        </div>
        <div className="panel__body publication-content">
          <div>
            <h3>Rights basis</h3>
            <p>{item.rights_basis}</p>
          </div>
          <dl className="facts">
            <dt>Release</dt>
            <dd>
              {item.file_intent.full_text_permission
                ? "Metadata and exact full text"
                : "Metadata only"}
            </dd>
            {source ? (
              <>
                <dt>Source file</dt>
                <dd>
                  {source.original_filename} (<Rev n={source.version_number} />)
                </dd>
                <dt>Checksum</dt>
                <dd className="mono publication-checksum">{source.sha256}</dd>
              </>
            ) : null}
            <dt>Embargo</dt>
            <dd>
              {item.embargo.scope === "NONE"
                ? "None"
                : item.embargo.scope.replaceAll("_", " ")}
            </dd>
            {item.embargo.until ? (
              <>
                <dt>Release time</dt>
                <dd>
                  <ExactTime value={item.embargo.until} />
                </dd>
              </>
            ) : null}
          </dl>
        </div>
      </section>
      {item.state === "PENDING" ? (
        <section className="panel" aria-labelledby="publication-decision-title">
          <div className="panel__head">
            <h2 id="publication-decision-title" className="panel__title">
              Decision
            </h2>
            <span className="panel__note">Faculty governance</span>
          </div>
          <PublicationDecisionForm me={me} requestId={item.id} />
        </section>
      ) : item.decision ? (
        <Notice
          tone={item.state === "APPROVED" ? "success" : "warning"}
          title={
            item.state === "APPROVED"
              ? "Publication approved"
              : "Publication rejected"
          }
        >
          <p>{item.decision.rationale}</p>
          <p>
            Recorded by {item.decision.decided_by.display_name} at{" "}
            <ExactTime value={item.decision.decided_at} />.
          </p>
          {item.publication_record ? (
            <p>
              Public identifier:{" "}
              <span className="mono">
                {item.publication_record.public_identifier}
              </span>
            </p>
          ) : null}
        </Notice>
      ) : null}
      {item.publication_record ? (
        <PublicRecordPanel
          me={me}
          requestId={item.id}
          record={item.publication_record}
        />
      ) : null}
      <p className="muted publication-return-link">
        <Link to={QUEUE.to}>Return to publication requests</Link>
      </p>
    </div>
  );
}

function publicStatus(record: PublicationRecord): string {
  if (record.withdrawal) return "Withdrawn: not public";
  if (record.embargo.scope === "ALL_CONTENT" && !record.embargo_released_at) {
    return "Embargoed: not public until the release is recorded";
  }
  if (record.embargo.scope === "FULL_TEXT" && !record.embargo_released_at) {
    return "Public metadata; full text embargoed";
  }
  return "Public";
}

/** RM-071: the approved record's public state, and withdrawal for the Dean. */
function PublicRecordPanel({
  me,
  requestId,
  record,
}: {
  me: Me;
  requestId: string;
  record: PublicationRecord;
}) {
  return (
    <section className="panel" aria-labelledby="publication-record-title">
      <div className="panel__head">
        <h2 id="publication-record-title" className="panel__title">
          Public record
        </h2>
        <span className="panel__note">Faculty governance</span>
      </div>
      <dl className="panel__body facts">
        <dt>Public identifier</dt>
        <dd className="mono">{record.public_identifier}</dd>
        <dt>Public access</dt>
        <dd>{publicStatus(record)}</dd>
        {record.embargo_released_at ? (
          <>
            <dt>Embargo released</dt>
            <dd>
              <ExactTime value={record.embargo_released_at} />
            </dd>
          </>
        ) : null}
        {!record.withdrawal ? (
          <>
            <dt>Public page</dt>
            <dd>
              <Link to={"/public/research/" + record.public_identifier}>
                Open the public page
              </Link>
            </dd>
          </>
        ) : null}
      </dl>
      {record.withdrawal ? (
        <div className="panel__body">
          <Notice tone="warning" title="Publication withdrawn">
            <p>{record.withdrawal.rationale}</p>
            <p>
              Recorded by {record.withdrawal.withdrawn_by.display_name} at{" "}
              <ExactTime value={record.withdrawal.withdrawn_at} />. It is kept
              as internal history.
            </p>
          </Notice>
        </div>
      ) : (
        <PublicationWithdrawalForm
          me={me}
          requestId={requestId}
          recordId={record.id}
        />
      )}
    </section>
  );
}
