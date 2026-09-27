import { useQuery } from "@tanstack/react-query";
import { useId } from "react";

import { fetchSystemReadiness } from "../../api/system";
import { Badge } from "../../ui/Badge";
import { Notice, ProblemNotice, Skeleton } from "../../ui/States";

const DISPLAY_NAMES: Record<string, string> = {
  postgres: "PostgreSQL + pgvector",
  neo4j: "Neo4j graph",
  document_storage: "Document storage",
};

function StateBadge({
  status,
}: {
  status: "ready" | "degraded" | "unavailable";
}) {
  return (
    <Badge tone={status === "ready" ? "success" : "warning"}>
      {status === "ready"
        ? "Ready"
        : status === "degraded"
          ? "Degraded"
          : "Unavailable"}
    </Badge>
  );
}

/** Readiness of the services ResearchMAP depends on, refreshed every 10 seconds. */
export function ServiceStatus() {
  const titleId = useId();
  const readiness = useQuery({
    queryKey: ["system-readiness"],
    queryFn: ({ signal }) => fetchSystemReadiness(signal),
    retry: false,
    refetchInterval: 10_000,
  });

  return (
    <section className="panel service-status" aria-labelledby={titleId}>
      <div className="panel__head">
        <h2 id={titleId} className="panel__title">
          Service status
        </h2>
        {readiness.data ? <StateBadge status={readiness.data.status} /> : null}
      </div>

      {readiness.isPending ? (
        <div className="panel__body">
          <Skeleton label="Checking the local stack…" rows={2} variant="text" />
        </div>
      ) : null}

      {readiness.isError ? (
        <div className="panel__body">
          <ProblemNotice
            error={readiness.error}
            title="The API cannot be reached."
            fallback="Check the frontend and API container logs, then retry."
            onRetry={() => void readiness.refetch()}
            retryLabel="Retry check"
          />
        </div>
      ) : null}

      {readiness.data ? (
        <>
          <div className="service-status__summary">
            {readiness.data.status === "degraded" ? (
              <Notice
                tone="warning"
                role="status"
                title="The workspace is running in degraded mode."
              >
                Resolve the unavailable dependency shown below.
              </Notice>
            ) : (
              <Notice
                tone="success"
                role="status"
                title="The local stack is ready."
              >
                All required dependency checks passed.
              </Notice>
            )}
          </div>
          <ul className="dependency-list" aria-label="Dependency readiness">
            {readiness.data.dependencies.map((dependency) => (
              <li className="dependency" key={dependency.name}>
                <div>
                  <p className="dependency__name">
                    {DISPLAY_NAMES[dependency.name] ?? dependency.name}
                  </p>
                  <p className="dependency__detail">{dependency.detail}</p>
                </div>
                <StateBadge status={dependency.status} />
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </section>
  );
}
